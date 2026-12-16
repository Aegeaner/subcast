# The shell is always a line; the picker is a screen

A run with no arguments opens the append-only line shell, on a terminal and in a pipe alike. The shell's help, commands and output stay in one scrollback, and saved feeds are printed by `/list` rather than shown in a full-screen list.

Only the key-driven episode picker uses a full-screen Rich view, and only when both input and output are terminals. A pipe, redirected input or an injected line reader keeps typed selection, so scripts, tests and terminals without key input stay usable and deterministic.

## Considered Options

- A full-screen feed browser around the shell. It hid the prompt and `/help`, broke typing commands, and duplicated the feeds view that `/list` already prints.
- Always using the full-screen picker. It breaks piped scripts, loses the simple line protocol and makes the picker harder to test.
- Replacing the line shell entirely. It removes the completions, `/help` output and scripted drive that the command interface already guarantees.
