# Changelog

## 0.8.4 — 2026-12-10

- Parse complete CSI/SS3 navigation sequences, including modifier variants and sequences split across delayed terminal reads; isolated Escape remains the back key.
- Add a real pseudo-terminal regression check for delayed, modified down-arrow input before selecting an action.

## 0.8.3 — 2026-12-10

- Fix TUI panel width drift and duplicate title rows; render compact layouts for shorter terminals.
- Read arrow-key sequences from the terminal file descriptor without Python's buffered stdin, restoring reliable up/down navigation.
- Add pseudo-terminal tests for actual arrow navigation and panel-width alignment.

## 0.8.2 — 2026-12-10

- Replace the minimal menu with a full-screen Graphi-style TUI: banner, workspace/toolchain status, contextual descriptions, keyboard navigation, nested pwn playbooks, and install quick start.
- Make the launcher and optional installer roles explicit; document the single recommended command to run.
- Expand real-pwntools local end-to-end tests to cover argv BOF, data-only overwrite, custom canary, and executable static i386 call-frame fixtures.

## 0.8.1 — 2026-12-10

- Validate remote host/port inputs before embedding them in generated scripts.
- Make generated clients reject malformed positional arguments rather than accidentally launching a local target.
- Preserve the challenge working directory in generated symbolic-execution clients.
- Add real-pwntools local integration coverage for generated ret2win and format-string scripts (synthetic local fixtures only).
- Add CLI smoke checks and syntax checks for Python examples in `RESEARCH.md`; run them in CI with the exploit dependency installed.
- Document researched pwntools solution patterns and their limits in `RESEARCH.md`.

This release is for authorized educational CTF/lab workflows. It does not turn Binerio into a universal exploit solver or constitute validation against production targets or live challenge services.
