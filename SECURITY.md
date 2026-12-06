# Security

LibrePyCalc runs Python code from spreadsheet formulas on your computer.

## Current limits (read before installing)

- Code in a `=PY()` formula runs as your user, in a separate Python process with a 10-second limit.
- That process has no connection back to LibreOffice, but it is **not a sandbox**. It can read and write files and use the network.
- The planned sandbox (stage 4) adds source checks, a macro-security gate, and temp-only writes. Even then it will stop accidental and casual misuse, not a determined attacker.

**Do not open spreadsheets from untrusted sources while LibrePyCalc is installed.**

## Reporting a problem

Please report security issues privately through GitHub's **Security → Report a vulnerability** form on this repository, not as a public issue.
