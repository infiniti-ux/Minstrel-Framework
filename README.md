# Minstrel-Framework

Modular security-learning and assessment toolkit. New modules live in their own folders and keep their setup, usage, and safety scope documented alongside the tool.

## Modules

- [Minstrel Direct](Direct/README.md) — web content discovery and authorized surface auditing.
- [Minstrel Graphi](Graphi/README.md) — cryptanalysis learning and analysis helpers.
- [Minstrel Recon](Recon/README.md) — network and service reconnaissance.
- [Minstrel Binerio](minstrel-binerio/README.md) — lightweight pwn triage plus selected i386/x86-64 argv/stack-overflow, ret2win, read-only format-string, staged-pointer, and known-file canary challenge helpers.

## Binerio quick start

From the repository root, launch the interactive TUI with the single entrypoint:

```bash
./minstrel-binerio/minstrel-binerio
```

`minstrel-binerio/setup-minstrel-binerio.sh` is optional if you want a command symlink in `~/.local/bin`; the Python implementation, dependency lists, tests, and docs are not separate apps to install.

Minstrel Binerio is a CTF-oriented triage/solver for selected pwn patterns, not a universal exploit solver. Its core workflow is CPU-only and does not require GPU/NPU acceleration.
