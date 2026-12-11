# Changelog

## 0.8.1 — 2026-12-10

- Validate remote host/port inputs before embedding them in generated scripts.
- Make generated clients reject malformed positional arguments rather than accidentally launching a local target.
- Preserve the challenge working directory in generated symbolic-execution clients.
- Add real-pwntools local integration coverage for generated ret2win and format-string scripts (synthetic local fixtures only).
- Add CLI smoke checks and syntax checks for Python examples in `RESEARCH.md`; run them in CI with the exploit dependency installed.
- Document researched pwntools solution patterns and their limits in `RESEARCH.md`.

This release is for authorized educational CTF/lab workflows. It does not turn Binerio into a universal exploit solver or constitute validation against production targets or live challenge services.
