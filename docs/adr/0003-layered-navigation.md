# Ctrl-C goes back one level

Ctrl-C steps back one level: it stops playback and returns to the same feed's episode list, and from the episode list it returns to the shell prompt and prints the saved feeds. An interrupt at the prompt ends nothing; a signal asking the run to end still ends it.

## Consequences

- `cli.run_once` keeps the episode picker open across playback interruptions; the key picker lets its own Ctrl-C propagate so the shell can go up a level.
- Signal termination remains `cli.Stopped` and is never treated as navigation.
