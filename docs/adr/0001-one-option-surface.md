# One option surface for every shell action

Shell commands turn into the same command-line arguments the parser already knows, and all of them run through `cli.run_once`. Typing `/feed c4` at the shell prompt and running `subcast --feed c4` therefore share one parser, one picker, one pipeline and one player rather than growing separate code paths.

## Considered Options

- Calling domain functions directly from the shell. It is simpler for one command, but the shell would drift from the command line and every new option would need two implementations.
- Keeping shell commands but driving playback from a second orchestration loop. The shell and the command line would disagree about Ctrl-C, caching and preparation.
