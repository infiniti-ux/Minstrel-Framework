# Minstrel Binerio

**Local-first binary-exploitation (pwn) triage module** for Minstrel Framework. Version `0.8.2`. (CTF-oriented TUI and solver updates; specialized patterns remain intentionally limited.)

> Binerio is an educational assistant for binaries and challenge instances you own or are explicitly authorized to test. The Binerio generator does not make network connections: it can emit a pwntools client for a remote endpoint only when you explicitly provide that challenge's host and port, and you then choose to run the generated script. It does not claim to solve every pwn challenge. Static analysis is heuristic: a suspicious import is only a lead, not proof of a vulnerability.

## What is implemented

- Researched, source-linked Python/pwntools patterns for the requested introductory categories—argv crash-handler BOF, ret2win, cdecl arguments with NX, disclosed custom canaries, and read-only format-string leaks—are documented in [RESEARCH.md](RESEARCH.md). The examples are local-first and distinguish upstream writeup techniques from what Binerio actually automates.
- Release changes and hardening notes are tracked in [CHANGELOG.md](CHANGELOG.md).

- Red-accent full-screen TUI aligned with the Graphi/Minstrel workspace pattern: ASCII identity banner, toolchain/status panel, numbered contextual menus, arrow/j-k navigation, nested pwn playbooks, install quick start, and a non-TTY text menu.
- Local ELF triage using `readelf`/`file`: architecture, ELF type, PIE, NX, canary, RELRO, imported functions and candidate challenge symbols.
- Heuristic review notes for common input/copy/format functions and a mitigation-aware learning checklist.
- Auto-solve path for common non-PIE, no-compiler-canary i386/x86-64 ret2win challenges using `gets()` or statically obvious oversized `read()` / `fgets()` calls and a likely `win`/`flag` function. On i386 it also recovers contiguous immediate-checked cdecl arguments (the picoCTF Buffer Overflow 2 shape) and emits a `p32` ROP-style return frame.
- A local-only beginner argv-overflow helper recognizes `strcpy(buf,input)` plus an explicit `SIGSEGV` flag handler (picoCTF Buffer Overflow 0 shape) and triggers the crash path with a bounded command-line argument. It deliberately does not pretend this process-argv protocol is a remote `nc` protocol.
- Additional data-only stack overwrite candidate for x86/i386 or x86-64 binaries: recognizes an unbounded `gets()` into a frame-local buffer followed by a comparison of a nearby stack value to an immediate constant, then emits the calculated offset and correctly sized little-endian value. If the ELF also imports `system()` and contains `/bin/sh`, the generated client sends `/bin/cat flag; exit` after the overwrite to retrieve a classic lab flag automatically. This is a disassembly heuristic; verify the branch and target before using it. It refuses canary-protected targets. The command is never sent during analysis or script generation; it only runs if the user executes the generated client.
- A tightly scoped canary challenge helper recognizes picoCTF-style application canaries checked with `memcmp`, when the matching `canary.txt` is supplied. It restores the known file bytes, derives the local guard and return slots from disassembly, and emits a ret2win candidate. This is **not** a bypass for random GCC/glibc TLS stack canaries: those are detected and still refused.
- Stack engines accept C source or ELF; source compilation is reproducible and disables compiler stack canaries, while supplied ELF analysis respects the binary's actual mitigations.
- Auto format-string fallback when C source shows an attacker-controlled `printf`/`fprintf` format, or as a low-confidence candidate when an ELF imports `printf`. It emits a bounded `%p` leak scanner, checks common flag formats, never uses `%n`, and shows raw leaks if it cannot recognize a flag.
- A targeted staged-format-string strategy for x86-64 source/binary pairs matching a heap-secret pointer check plus a stack-array element pointer check. It derives the positional `%p` arguments from the local disassembly and C source, reads the adjacent `secret.txt` as challenge input, then answers the program's staged prompts. It is deliberately signature-gated, requires the provided secret file, and does not infer arbitrary multi-stage format-string challenges.
- Optional bounded symbolic-execution strategy via angr for x86-64, non-PIE, no-canary targets with a success-named function. In `auto`, it is tried only when angr is already installed and earlier strategies did not match; explicit `--mode symbolic` is also available.
- When given `--remote HOST PORT`, the generated script connects to that explicitly supplied CTF service; with no endpoint it runs against the selected local ELF. The CLI validates host/port syntax, and generated scripts reject malformed positional arguments rather than silently falling back to local execution. `--binary` lets you analyze the exact provided ELF while still using the source for sink detection.
- Optional placeholder scaffold for cases outside that narrow pattern.
- No GPU/AI dependency. Triage and exploit generation are small bounded local tasks, deliberately lightweight for Ryzen AI 5 330-class laptops. The generated exploit needs Python + pwntools; GDB/ROPgadget/ropper are optional helpers.

## Scope and realistic coverage

There is no general solver that can reliably solve *all* solvable pwn tasks. Challenge outcomes may depend on source-level logic, runtime/library versions, ASLR, input protocol, heap state, kernel behavior, custom allocators, or remote service setup. Some tasks also require reasoning or a vulnerability that static imports cannot reveal. Binerio therefore automates initial inventory and strategy triage, not exploit discovery or universal flag extraction.

Automatic strategies are deliberately bounded: signal-handler-triggering argv `strcpy()` overflows; fixed-address i386/x86-64 ret2win via `gets()` or statically obvious oversized `read()` / `fgets()` to a named success function; immediate-checked i386 cdecl arguments; an x86/x86-64 data-only overwrite candidate for `gets()` plus an immediate comparison against a nearby stack value; read-only format-string `%p` leak scanning; a signature-gated multi-stage heap/stack pointer check; a signature-gated known-file canary restore; and optional bounded angr reachability to a success-named function. Ordinary ret2win requires PIE/compiler-canary absent; the data-only helper refuses compiler canaries but does not need a fixed code address. The canary helper only works when the challenge exposes its custom guard in adjacent `canary.txt`; it does not bypass random compiler TLS canaries. Symbolic mode still refuses PIE/canary and searches only small stdin inputs. Format scanning is heuristic and opens at most two short sessions of up to 32 probes each. The exact compiler layout matters; source parameter placement, optimized/frame-pointer-omitted code, indirect comparisons, and custom I/O are not generally inferred. Remote ret2win/symbolic payloads require matching builds. Other cases—format-string writes, ret2libc/complex ROP, canary/PIE leaks, heap, kernel pwn, and protocol-specific handshakes—still need more engines or manual work.

### Topic-by-topic compatibility check

I fetched local source/ELF mirrors for picoCTF 2018 Buffer Overflow 0, picoCTF 2022 Buffer Overflow 1/2/3, and picoCTF 2024 Format String 1 into the Git-ignored `picoctf-challenges/` directory. **No upstream challenge service was contacted.** The two 2022 ret2win ELFs were analyzed statically; the sandbox lacks the 32-bit dynamic loader, so those upstream ELF32 files were not executed. The 2024 Format String 1 mirror ELF was run locally with synthetic files/flag and Binerio recovered the dummy flag. In addition, the canary source was compiled as a local 64-bit analog with a synthetic flag; the generated canary script passed the guard and reached `win()`. These checks do not claim an official remote or challenge flag was solved.

| Topic / public reference | Local check | Current result |
| --- | --- | --- |
| Basic BOF that overwrites a neighboring stack value (such as the key check discussed in [pwnable.kr bof writeups](https://github.com/0xatom/BOF-Tutorials/blob/master/pwnablekr-bof.md)) | Compiled a `gets()` + 32-byte buffer + local `key == 0xcafebabe` fixture. | **Passed on this local-variable shape:** inferred offset 44 and a 4-byte `0xcafebabe` overwrite; the generated script printed the dummy flag. Function-argument layouts vary by ABI/compiler; the x86-64 by-value parameter fixture is explicitly rejected rather than guessed. |
| picoCTF 2018 Buffer Overflow 0 (crash handler) | Fetched the mirrored source/ELF; compiled the source locally for the 64-bit runtime and invoked its `argv[1]` `strcpy()` overflow with a synthetic local flag. | **Passed on the local build:** generated a bounded process-argument payload and triggered the explicit SIGSEGV handler, which printed `FLAG{...}`. This is a local argv challenge, not a TCP exploit. |
| Shell-on-success BOF (the public pwnable.kr writeup sends `cat flag` after reaching `/bin/sh`) | Compiled a local fixture with the compared key and `system("/bin/sh")`; ran the generated script with a local pwntools transport stub. | **Passed locally:** when both imported `system()` and the `/bin/sh` string are detected, the script waits for the overflow input to be consumed, sends `/bin/cat flag; exit`, and prints the dummy flag. It does not run that command during analysis/generation. |
| Classic i386 argument layout | Parsed a minimal ELF32 fixture with buffer at `ebp-0x2c` and compared argument at `ebp+8`. | **Static analysis passed:** inferred offset 52 and generated a `p32` payload. The fixture validates disassembly parsing only; it is not the original pwnable.kr binary and was not run as an exploit. |
| Ret2win ([ROP Emporium ret2win](https://ropemporium.com/challenge/ret2win.html)) | Compiled an x86-64, fixed-address, no-canary challenge-shaped fixture and executed the generated payload against the local ELF. | **Passed on the supported shape:** found offset 40 and called `win`, printing the dummy flag. The generated ELF had NX enabled, so this also verifies that NX does not prevent return-to-existing-code. This was not the upstream ROP Emporium binary. |
| picoCTF 2022 Buffer Overflow 1 | Fetched the mirrored ELF32/source and analyzed its `gets()` call and `win` symbol. | **Static result:** inferred offset 44 and generated the `p32(0x080491f6)` path. Original ELF32 execution was not possible in this sandbox because `/lib/ld-linux.so.2` is absent; no official flag was verified. |
| picoCTF 2022 Buffer Overflow 2 (NX enabled) | Fetched the mirrored ELF32/source and inspected `win`'s cdecl argument comparisons. | **Static result:** inferred offset 112 and recovered arguments `0xcafef00d`, `0xf00df00d`; emitted the 32-bit return/argument frame. Original ELF32 execution was not possible here; NX remains compatible because the payload calls existing code, not injected stack code. |
| picoCTF 2022 Buffer Overflow 3 (challenge-specific canary) | Fetched the mirrored ELF32/source plus adjacent `canary.txt` (`BiRd`); statically derived the local guard and return slots. Recompiled the same source shape as a 64-bit local fixture and executed Binerio's generated script against a synthetic flag. | **Local analog passed:** restored the known four-byte file canary, preserved it, and reached `win()`. Static upstream ELF32 offsets: canary at 64, return address at 84. This is a custom static file guard, not a random compiler TLS canary; no remote instance/flag was used. |
| Basic format-string stack leak ([picoCTF 2024 Format String 1](https://play.picoctf.org/practice/challenge/434)) | Fetched the mirrored source and ELF, supplied synthetic local menu files/flag, and ran Binerio's generated `%p` probe using a local transport stub. | **Passed on the mirrored local ELF:** it reconstructed `picoCTF{format_string_validation_dummy}`. A regression fix increased each batch to 32 probes so flag words spanning the old batch boundary are decoded together. The probe remains read-only and never uses `%n`; no official flag/service was contacted. |
| Staged heap + stack pointer checks (`These Are Memory`, supplied Drive archive) | Ran Binerio's generated `%p`-only interaction against the supplied PIE x86-64 binary and its adjacent `secret.txt`; `flag.txt` was a synthetic local fixture. | **Passed the actual local binary's checks:** derived `%164$p` for the heap pointer and `%22$p` for the `tes[10]` stack pointer, then reached `win()` and printed `FLAG{these_are_memory_local_success}` from the dummy flag file. The archived challenge's actual flag was not present or verified. |
| NX | Compiled/analyzed the ret2win fixture with NX enabled and ran its generated ret2win payload. | **Recognized and compatible with ret2win.** NX prevents executing injected stack bytes; it is not a blocker to calling existing code. Binerio does not generate shellcode or general ROP chains. |
| Compiler stack canary | Compiled an x86-64 `-fstack-protector-all` overflow target and analyzed/attempted the simple ret2win path. | **Detected; generic exploit generation refused.** Binerio has no TLS canary leak/brute-force bypass. Its separate known-file helper is only for the explicit picoCTF-style application guard described above. |

The tests exercise compiled local fixtures and generated scripts. Transport stubs are used in deterministic unit checks; when pwntools is installed, end-to-end tests also launch real local processes for argv crash-handler BOF, ret2win, data-only overwrite, format-string leak, the custom file-canary analog, and a runnable static i386 call-frame fixture. Test clients explicitly reject any remote use, and all output flags are synthetic. The canary execution fixture uses the disclosed `canary.txt` pattern; a separate compiler-TLS canary test remains a refusal case. The executable i386 run uses a purpose-built static assembly fixture with a synthetic flag because this sandbox lacks the 32-bit dynamic loader required by the mirrored challenge ELF; it validates the generated cdecl frame, not the upstream challenge binary's runtime. Source-only `solve chall.c` compiles with stack protection disabled for repeatable introductory exploitation; use `analyze` on the supplied ELF or `solve chall.c --binary ./official-elf` to assess the actual challenge protections. Results do not establish compatibility with changed compiler layouts, PIE, remote libc, or challenge-specific I/O.

## Install / run

**Run this one file to launch the interactive TUI from the repository root:**

```bash
./minstrel-binerio/minstrel-binerio
```

You do **not** install every file in this directory. The file roles are:

| File | What to do with it |
| --- | --- |
| `minstrel-binerio` | **The launcher to run.** It starts the Python application and opens the TUI when no command is supplied. |
| `minstrel-binerio.py` | Application implementation called by the launcher. Normally, do not run or install it separately. |
| `setup-minstrel-binerio.sh` | Optional convenience installer; creates a symlink in `~/.local/bin`. Run only if you want the `minstrel-binerio` command on your PATH. |
| `requirements-exploit.txt` | Optional Python dependencies for running generated pwntools scripts—not needed to open the TUI or analyze an ELF. |
| `requirements-symbolic.txt` | Optional, heavier angr dependency for the bounded symbolic mode only. |
| `README.md`, `RESEARCH.md`, `CHANGELOG.md`, `tests/` | Documentation, researched examples, release notes, and developer tests. These are not installers. |

Optional PATH installation:

```bash
./minstrel-binerio/setup-minstrel-binerio.sh
# Then, in a new shell (or after adding ~/.local/bin to PATH):
minstrel-binerio
```

Core requirements: Python 3.10+, GCC (for `.c` input), and GNU binutils (`readelf`, `objdump`, `nm`). `file` is recommended. Generated exploit scripts require optional pwntools; bounded symbolic mode optionally requires angr; GDB/checksec/ROPgadget/ropper are optional analysis helpers.

```bash
cd minstrel-binerio
./minstrel-binerio                         # same interactive TUI
./minstrel-binerio tools
./minstrel-binerio analyze ./path/to/challenge
./minstrel-binerio solve ./chall.c -o ./exploit.py
./minstrel-binerio solve ./chall --remote challenge.host 12345 -o ./exploit.py
./minstrel-binerio solve ./chall.c --remote challenge.host 12345 -o ./exploit.py
./minstrel-binerio solve ./chall --mode fmtstr --remote challenge.host 12345 -o ./fmt-probe.py
./minstrel-binerio solve ./chall --mode symbolic -o ./symbolic-exploit.py
./minstrel-binerio solve ./chall.c --binary ./chall --remote challenge.host 12345 -o ./exploit.py
./minstrel-binerio solve ./chall --remote challenge.host 12345 -o ./exploit.py --force
./minstrel-binerio scaffold ./path/to/challenge -o ./solve_local.py
./setup-minstrel-binerio.sh                # optional symlink into ~/.local/bin
```

Debian/Ubuntu/Kali base packages (optional tools are intentionally not installed automatically):

```bash
sudo apt install build-essential binutils file gdb python3-venv
```

For a legacy 32-bit challenge source, install multilib and compile an explicit ELF; Binerio's default source build uses the host's native architecture:

```bash
sudo apt install gcc-multilib libc6-dev-i386
gcc -m32 -O0 -fno-stack-protector -no-pie -o ./chall32 ./chall.c
./minstrel-binerio solve ./chall32 -o ./exploit.py
```

Then continue with the optional Python dependencies:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-exploit.txt
# Optional; heavier CPU/RAM use and not required for the default solver:
python -m pip install -r requirements-symbolic.txt
```

`solve` compiles with `-O0 -fno-stack-protector -no-pie` unless `--binary` is supplied. This makes a simple local demo reproducible, but may not match a separately compiled server binary; verify challenge build flags and function address before using the generated remote script. The script itself does not run during generation. Generated files are written atomically and existing files are not overwritten unless `--force` is passed; symlink output paths are refused. A remote connection is made only when you run that script with an explicitly configured endpoint. Use only the challenge service you are authorized to access. The `scaffold` command remains local-only and contains TODO placeholders.

## Ryzen efficiency notes

- The core workflow is CPU-only and uses no ML models, GPU runtime, or background service.
- Analysis invokes a few bounded `readelf`/`file` processes; it does not fuzz, brute-force, or start long-lived workers.
- Default triage/ret2win/format-probe generation is CPU-only and lightweight. Optional angr mode is heavier; it is never installed or invoked unless available, and its search is bounded by input sizes, active-state count, and step/time checks.
- On battery or a thin laptop, omit angr or invoke `--mode symbolic` only for smaller targets. There is no special Ryzen AI/NPU code path or GPU requirement.

## Learning/research map

A useful progression surfaced by the platform curricula and practice labs:

1. **Foundations:** C memory layout, little-endian encoding, Linux process/ELF basics, x86-64 calling convention, GDB, and pwntools.
2. **Intro memory corruption:** stack overflows, control of adjacent variables, and format-string reads/writes.
3. **Mitigations:** NX, stack canaries, PIE/ASLR, RELRO; learn to interpret each before choosing a technique.
4. **Code reuse:** ret2win, ret2libc, ROP, stack pivots, and eventually constrained techniques such as SROP/ret2dlresolve.
5. **Heap and specialized targets:** allocator internals/use-after-free, then architecture/kernel-specific exploitation only in purpose-built labs.

This is a study sequence, not a promise that a particular mitigation maps to one exploit. The exact challenge source, binary and runtime matter.

### Platforms and references

| Platform/resource | Pwn learning focus | Binerio relevance |
| --- | --- | --- |
| [CyLab Security Academy / picoCTF Challenge Library](https://cylabacademy.org/learners.html) · [Guides](https://learn.cylabacademy.org/resources) | Official paths include “Low Level Binary Intro”; its binary exploitation guide lists stack overflows, format strings, shellcoding, and ROP. | Start with the challenge source/binary and intended hints; Binerio auto-solves only its supported fixed-address overflow family and offers limited format-leak/symbolic helpers. |
| [picoCTF](https://picoctf.org/) | The learning site organizes challenges by topic/difficulty and has a Binary Exploitation category; it is now presented through CyLab Security Academy. | Good challenge collection for testing staged coverage, but individual solutions vary. |
| [pwn.college](https://pwn.college/) | Program-security modules sequence memory errors, stack smashing, canaries, ASLR, control hijacking, PIE, shellcode, and more. | Makes clear why one exploit template cannot cover all solvable tasks; use challenge-specific lessons for advanced cases. |
| [pwnable.kr](https://pwnable.kr/) | Wargame-style exploitation tasks arranged from introductory to advanced levels. | Use as deliberate practice; some tasks are not ordinary local ELF triage and have challenge-specific environments. |
| [ROP Emporium](https://ropemporium.com/) | Staged ROP challenges progress from ret2win through function calls, writes, bad characters, stack pivots, and ret2csu. | Useful progression after simple ret2win; Binerio currently does not build those ROP chains. |
| [Exploit Education Phoenix](https://exploit.education/phoenix/) | Purpose-built labs cover network programming, stack overflows, format strings, heap overflows, and shellcode fundamentals. | Good controlled test set for expanding future technique-specific solvers. |
| [how2heap](https://github.com/shellphish/how2heap) | Educational examples of allocator behavior and heap techniques. | Useful once stack/ELF basics are solid; heap exploitation is explicitly outside the current automation scope. |

A useful common topic map is: stack/control-flow basics → input and format bugs → NX/canary/PIE/ASLR/RELRO → code reuse (ret2win/ret2libc/ROP) → heap internals → architecture- or kernel-specific work. Platform labels do not guarantee identical challenge types or solve paths. These resources are primarily for hands-on learning, not evidence that a generic static analyzer can determine exploitability.

For picoCTF/CyLab exercises, begin with the challenge statement and provided source/binary, reproduce locally where permitted, and use the platform's own rules and hints. A solver should not scrape accounts or automatically attack platform infrastructure; use official challenge instances and only the authorized endpoint explicitly supplied for the challenge.

## CLI

```text
minstrel-binerio [--version] [analyze ELF | solve SOURCE.c-or-ELF [--mode auto|ret2win|fmtstr|symbolic] [--remote HOST PORT] [-o SCRIPT] | scaffold ELF [-o PATH] | tools]
```

`solve` auto-selects among its documented stack-value overwrite candidate, ret2win, format-leak, and optional symbolic strategies. For `.c` input it compiles but does not run the source; for ELF input it analyzes the supplied binary. `--mode symbolic` explicitly invokes angr if installed; `auto` only tries it as a final fallback when the package is present. It then writes a script. Example:

```bash
./minstrel-binerio solve chall.c --remote <HOST_FROM_NC> <PORT_FROM_NC> -o exploit.py
python3 exploit.py                 # connects to embedded host/port
# or, if no endpoint was embedded:
python3 exploit.py <HOST_FROM_NC> <PORT_FROM_NC>
```

Do not include the literal `nc` command prefix in arguments: pass its host and port separately. `analyze` is read-only. `scaffold` only writes a starter file and does not execute the target. Generation does not itself connect to any remote endpoint.

## Development checks

```bash
python3 -m unittest discover -s tests -v
python3 -m py_compile minstrel-binerio.py
```
