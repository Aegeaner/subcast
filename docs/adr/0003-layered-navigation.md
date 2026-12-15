# Ctrl-C goes back one level

In the browser, Ctrl-C steps back one screen: it stops playback and returns to the same feed's episode list, then returns from the episode list to the saved feed list, and leaves the shell only from the feed list. The same hierarchy applies to the line shell by returning to the prompt and printing the feeds, while an interrupt outside a listing still ends the run.

## Consequences

- `cli.run_once` keeps the episode picker open across playback interruptions; the key picker lets its own Ctrl-C propagate so the shell or browser can go up a level.
- Signal termination remains `cli.Stopped` and is never treated as navigation.
