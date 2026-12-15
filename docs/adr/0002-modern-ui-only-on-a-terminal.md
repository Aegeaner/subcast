# Modern screens only on a terminal

The Rich feed list and key-driven episode picker are used only when both input and output are terminals. A pipe, redirected input or an injected line reader keeps the append-only command shell and typed selection, so scripts, tests and terminals without key input stay usable and deterministic.

## Considered Options

- Always using the full-screen interface. It breaks piped scripts, loses the simple line protocol and makes the interactive screens harder to test.
- Replacing the line shell entirely. It removes the completions, `/help` output and scripted drive that the command interface already guarantees.
