"""The shell: the commands a run with no arguments reads."""

from __future__ import annotations

import threading
import time
from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console

from subcast import background, caching, cli, config, feeds, shell, ui


class Shell:
    """
    A shell whose commands are recorded rather than run.

    A test reads what the shell decided - the arguments each command meant,
    and what it said - and replaces `parse` or `once` when a command has to
    fail.
    """

    def __init__(self, *lines: str) -> None:

        self.script = list(lines)
        self.runs: list[list[str]] = []
        self.told: list[str] = []

    def parse(self, arguments: list[str]) -> list[str]:
        """
        The arguments a command means, which for a test is the command.
        """

        return arguments

    def once(self, arguments: list[str]) -> int:

        self.runs.append(arguments)

        return 0

    def typed(self, prompt: str) -> str | None:

        return self.script.pop(0) if self.script else None

    def run(
        self,
        jobs: caching.Caching | None = None,
    ) -> int:

        return shell.run(
            self.parse,
            self.once,
            read=self.typed,
            tell=self.told.append,
            jobs=jobs,
        )


def test_a_feed_command_is_the_menu_with_captions():
    assert shell.feed_arguments("bbcnews") == [
        "--feed",
        "bbcnews",
        "--pick",
        "--subs",
    ]


def test_a_url_is_a_feed_name_and_not_a_run_of_its_own():
    """
    URLs are the command line's business; the shell is for the feeds that
    were kept, and a URL typed at it is looked up as a name and found to be
    no feed at all.
    """

    url = "https://www.rte.ie/radio/radio1/this-week/"

    assert shell.feed_arguments(url) == [
        "--feed",
        url,
        "--pick",
        "--subs",
    ]


def test_a_feed_command_with_nothing_opens_the_built_in_feed():
    """
    Which is what a run with no arguments used to open on its own.
    """

    assert shell.feed_arguments("") == [
        "--feed",
        feeds.DEFAULT_NAME,
        "--pick",
        "--subs",
    ]


def test_the_commands_that_change_the_feed_list_are_the_options_they_mean():
    assert shell.add_arguments("c4 https://www.youtube.com/@Channel4News") == [
        "--add-feed",
        "--name",
        "c4",
        "https://www.youtube.com/@Channel4News",
    ]

    assert shell.remove_arguments("BBC News") == [
        "--remove-feed",
        "BBC News",
    ]


def test_a_command_without_enough_on_the_line_says_what_it_takes():
    box = Shell("/add c4", "/remove", "/list", "/quit")

    box.run()

    assert box.runs == [["--feeds"]]
    assert "    /add needs <alias> <url>" in box.told
    assert "    /remove needs <alias>" in box.told


def test_a_feed_can_be_kept_and_forgotten_from_the_shell(
    monkeypatch,
    tmp_path: Path,
    capsys,
):
    """
    The commands that write `feeds.json` run the command line's own code, so
    the name a feed may not already mean, what it is read by and what a
    refusal reads like are the same in the shell as anywhere else.
    """

    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)

    box = Shell(
        "/add c4 https://www.youtube.com/@Channel4News",
        "/list",
        "/remove c4",
        "/list",
        "/quit",
    )

    box.parse = cli.parse_args
    box.once = cli.run_once

    box.run()

    printed = capsys.readouterr().out

    assert "Feed: c4 (youtube)" in printed
    assert "Forgot: c4" in printed
    assert "1. c4  youtube  https://www.youtube.com/@Channel4News" in printed
    assert feeds.load() == []


def test_the_shell_runs_the_commands_it_is_given():
    box = Shell("/list", "/feed bbcnews", "/quit")

    assert box.run() == 0

    assert box.runs == [
        ["--feeds"],
        ["--feed", "bbcnews", "--pick", "--subs"],
    ]

    assert box.told == [shell.greeting()]


def test_cached_is_the_command_line_s_own_list():
    box = Shell("/cached", "/quit")

    assert box.run() == 0

    assert box.runs == [["--cached"]]
    assert "the same as: subcast --cached" in shell.help_for("cached")


def test_tasks_is_a_shell_command_of_its_own():
    jobs = caching.Caching()
    told: list[str] = []

    assert (
        shell.handle_line(
            "/tasks",
            lambda arguments: arguments,
            lambda arguments: 0,
            told.append,
            jobs,
        )
        is True
    )

    assert told[0].startswith("    Caching: 0 running, 0 queued, 0 threads active.")
    assert "No caching tasks in progress." in "\n".join(told)
    assert shell.help_for("tasks") is not None
    assert "the same as" not in shell.help_for("tasks")


def test_show_tasks_prints_running_progress_and_queued_tasks():
    jobs = caching.Caching()
    started = threading.Event()
    release = threading.Event()

    def work() -> None:
        background.say("    Transcribed: 1 min / 10 min (10%)", progress=True)
        started.set()
        release.wait(timeout=5)

    jobs.ask("one", "First", work)
    jobs.ask("two", "Second", lambda: None)

    assert started.wait(timeout=5)

    told: list[str] = []

    try:
        shell.show_tasks(jobs, told.append, interactive=False)

    finally:
        release.set()
        jobs.wait(timeout=5)

    text = "\n".join(told)

    assert "1 running, 1 queued, 1 thread active" in text
    assert "One task at a time." in text
    assert "First" in text
    assert "Second" in text
    assert "█" in text
    assert "10%" in text


def test_the_task_view_renders_counts_and_progress():
    status = caching.Status(
        running=1,
        queued=1,
        threads=1,
        worker="subcast-caching",
        tasks=(
            caching.Task(
                "one",
                "First",
                "running",
                "    Transcribed: 1 min / 10 min (10%)",
            ),
            caching.Task("two", "Second", "queued", ""),
        ),
    )

    rendered = StringIO()
    Console(
        file=rendered,
        force_terminal=False,
        width=120,
    ).print(ui.tasks_view(status))

    text = rendered.getvalue()

    assert "1 running, 1 queued, 1 thread active" in text
    assert "First" in text
    assert "Second" in text
    assert "█" in text
    assert "10%" in text


def test_watch_tasks_refreshes_and_leaves_on_q(monkeypatch):
    class Screen:
        def __init__(self, render, console) -> None:
            self.updates = 0

        def __enter__(self):
            return self

        def update(self) -> None:
            self.updates += 1

        def __exit__(self, *exc_info) -> None:
            pass

    screens: list[Screen] = []

    def screen(render, console):
        made = Screen(render, console)
        screens.append(made)
        return made

    monkeypatch.setattr(ui, "LiveScreen", screen)

    keys = iter([None, None, "q"])

    ui.watch_tasks(
        lambda: caching.Status(0, 0, 0, "", ()),
        keys=lambda timeout: next(keys),
        console=object(),
    )

    assert screens[0].updates == 2


def test_the_shell_stops_at_quit_and_at_the_end_of_its_input():
    quitting = Shell("/list", "/quit", "/list")
    ending = Shell("/list")

    quitting.run()
    ending.run()

    assert quitting.runs == [["--feeds"]]
    assert ending.runs == [["--feeds"]]

    # End of input leaves the terminal on a line of its own.
    assert ending.told[-1] == ""


def test_a_line_that_is_not_a_command_says_where_the_commands_are():
    box = Shell("/play", "/quit")

    box.run()

    assert box.runs == []
    assert "    no command '/play'; /help lists them" in box.told


def test_a_line_with_nothing_on_it_asks_again():
    box = Shell("", "   ", "/quit")

    box.run()

    assert box.runs == []
    assert box.told == [shell.greeting()]


def test_the_help_lists_every_command_with_what_it_does():
    """
    The list comes from the commands themselves, so a command cannot be
    missing from it, and what it says a command does is what that command
    was described as doing.
    """

    lines = shell.help_text(columns=80).splitlines()

    assert len(lines) == len(shell.COMMANDS)

    for name, command in shell.COMMANDS.items():
        written = f"  {name}{command.takes}"

        assert any(line.startswith(written) and command.does in line for line in lines)


def test_a_description_too_long_for_the_terminal_wraps():
    """
    It goes on saying itself indented, rather than pushing the rest of the
    list about.
    """

    lines = shell.help_text(columns=40).splitlines()

    assert len(lines) > len(shell.COMMANDS)
    assert max(len(line) for line in lines) <= 40


def test_help_can_show_one_command_in_full():
    """
    Which is what it is the same as on the command line, said as the
    arguments it means.
    """

    detail = shell.help_for("feed")

    assert "/feed [<name>]" in detail
    assert "the same as: subcast --feed <name> --pick --subs" in detail

    # The shell's own commands are not anything on the command line.
    assert "the same as" not in shell.help_for("quit")

    assert shell.help_for("nope") is None


def test_the_prompt_opens_with_the_help_and_help_prints_it_again():
    box = Shell("/help", "/quit")

    box.run()

    assert box.told[0] == shell.greeting()
    assert box.told[-1] == shell.greeting()


def test_help_naming_a_command_prints_that_one():
    box = Shell("/help feed", "/help nope", "/quit")

    box.run()

    assert any(shell.help_for("feed") in line for line in box.told)
    assert "    no command 'nope'; /help lists them" in box.told


def test_a_command_line_the_parser_refuses_is_one_command_not_the_shell():
    """
    A command line argparse will not take is the same as a URL that does
    not work: the shell waits for the next command.
    """

    box = Shell("/feed --oops", "/list", "/quit")

    def parse(arguments: list[str]) -> list[str]:

        if "--feed" in arguments:
            raise SystemExit(2)

        return arguments

    box.parse = parse

    box.run()

    assert box.runs == [["--feeds"]]


def test_an_interrupted_feed_returns_to_the_prompt_with_the_feeds():
    """
    Ctrl-C at an episode list stops the feed command, prints the saved feeds
    again and leaves the prompt for the next command.
    """

    box = Shell("/feed c4", "/quit")

    def once(arguments: list[str]) -> int:

        if arguments[0] == "--feed":
            raise KeyboardInterrupt

        box.runs.append(arguments)

        return 0

    box.once = once

    box.run()

    assert box.runs == [["--feeds"]]
    assert shell.STOPPED in box.told


def test_an_interrupt_at_the_prompt_does_not_end_the_shell():
    box = Shell("/list", "/quit")
    asked: list[str] = []

    def typed(prompt: str) -> str | None:

        asked.append(prompt)

        if len(asked) == 1:
            raise KeyboardInterrupt

        return box.script.pop(0)

    box.typed = typed

    box.run()

    assert box.runs == [["--feeds"]]
    assert shell.NOTHING_RUNNING in box.told


def test_a_signal_asking_the_run_to_end_ends_the_shell():
    """
    A SIGTERM arrives as `cli.Stopped`, which is not a command's to keep:
    a shell that is told to go away goes away.
    """

    box = Shell("/feed c4", "/list", "/quit")

    def once(arguments: list[str]) -> int:

        raise cli.Stopped

    box.once = once

    with pytest.raises(cli.Stopped):
        box.run()


def test_a_failure_the_command_did_not_report_is_still_the_command_s(
    capsys,
):
    """
    A traceback is not what the prompt is for: anything a command raises is
    reported the way a command line reports it, and the shell reads on.
    """

    box = Shell("/feed c4", "/list", "/quit")

    def once(arguments: list[str]) -> int:

        if arguments[0] == "--feed":
            raise RuntimeError("a command that failed")

        box.runs.append(arguments)

        return 0

    box.once = once

    box.run()

    assert box.runs == [["--feeds"]]
    assert "Error: a command that failed" in capsys.readouterr().err


def test_a_typed_line_is_read_and_the_end_of_it_is_not(monkeypatch):
    """
    Ctrl-D at the prompt ends the shell rather than looping on a prompt
    nobody is answering.
    """

    monkeypatch.setattr(
        "builtins.input",
        lambda prompt: "hello",
    )

    assert shell.typed_line(shell.PROMPT) == "hello"

    def end_of_input(prompt: str) -> str:

        raise EOFError

    monkeypatch.setattr(
        "builtins.input",
        end_of_input,
    )

    assert shell.typed_line(shell.PROMPT) is None


class Readline:
    """
    The line editor the prompt reads with, as the prompt uses it: the line
    readline would be completing on, and what it was told about TAB.
    """

    def __init__(
        self,
        line: str,
        word_start: int,
        word_end: int,
    ) -> None:

        self.buffer = line
        self.word_start = word_start
        self.word_end = word_end
        self.completer = None
        self.bindings: list[str] = []

    def get_line_buffer(self) -> str:

        return self.buffer

    def get_begidx(self) -> int:

        return self.word_start

    def get_endidx(self) -> int:

        return self.word_end

    def set_completer(self, complete) -> None:

        self.completer = complete

    def parse_and_bind(self, binding: str) -> None:

        self.bindings.append(binding)


def keep(
    monkeypatch,
    tmp_path: Path,
    *names: str,
) -> None:
    """
    A feeds file holding `names`, in that order, in a config directory of
    the test's own.
    """

    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)

    for number, name in enumerate(names):
        feeds.add(name, f"https://example.test/{number}")


def test_tab_completes_a_feed_from_the_first_letters_of_its_name(
    monkeypatch,
    tmp_path: Path,
):
    keep(
        monkeypatch,
        tmp_path,
        "bbcnews",
        "c4",
    )

    # "/feed bb", the word `bb` running from 6 to 8.
    assert shell.completions("/feed bb", 6, 8) == ["bbcnews"]

    # "/feed c", the word `c`.
    assert shell.completions("/feed c", 6, 7) == ["c4"]


def test_a_name_is_completed_whatever_case_it_was_typed_in(
    monkeypatch,
    tmp_path: Path,
):
    """
    A feed is asked for by name rather than by spelling, so `BB` is the
    same request as `bb` and the completion puts the name back the way it
    was kept.
    """

    keep(
        monkeypatch,
        tmp_path,
        "bbcnews",
    )

    assert shell.completions("/feed BB", 6, 8) == ["bbcnews"]


def test_a_name_with_a_space_in_it_is_completed_a_word_at_a_time(
    monkeypatch,
    tmp_path: Path,
):
    """
    What is offered replaces the word being completed and only that word, so
    the part of the name already on the line stays where the user put it:
    completing `n` into `News` leaves `/feed bbc News`, which is the name
    that was kept.
    """

    keep(
        monkeypatch,
        tmp_path,
        "BBC News",
    )

    # "/feed bbc n", the word `n` running from 10 to 11.
    assert shell.completions("/feed bbc n", 10, 11) == ["News"]

    # "/feed bb": the name is completed whole from its first word.
    assert shell.completions("/feed bb", 6, 8) == ["BBC News"]


def test_tab_with_nothing_typed_offers_every_feed_in_the_order_kept(
    monkeypatch,
    tmp_path: Path,
):
    keep(
        monkeypatch,
        tmp_path,
        "c4",
        "bbcnews",
    )

    # "/feed ", the word after the command being empty.
    assert shell.completions("/feed ", 6, 6) == [
        "c4",
        "bbcnews",
    ]


def test_nothing_but_the_name_after_feed_is_completed(
    monkeypatch,
    tmp_path: Path,
):
    """
    The prompt has one thing to offer. An alias typed at `/add` or
    `/remove`, or the command itself, is readline's to complete from
    somewhere else - and readline is told there is nothing here rather than
    given something to put in the line.
    """

    keep(
        monkeypatch,
        tmp_path,
        "bbcnews",
    )

    # readline splits on `/`, so the word `/feed` is completing is `feed`.
    assert shell.completions("/feed", 1, 5) == []

    # Each of these is the line, and the word the cursor would be in.
    for line, word_start, word_end in (
        ("/add b", 5, 6),
        ("/remove b", 8, 9),
        ("/help b", 6, 7),
        ("/list", 1, 5),
        ("bbcnews", 0, 7),
    ):
        assert shell.completions(line, word_start, word_end) == []


def test_a_feed_kept_or_forgotten_is_completed_at_once(
    monkeypatch,
    tmp_path: Path,
):
    """
    Nothing is held from the last TAB: the names are the feeds file read
    when TAB is pressed, so `/add` and `/remove` in this session are in the
    next completion without an index to keep in step.
    """

    keep(
        monkeypatch,
        tmp_path,
        "bbcnews",
    )

    assert shell.completions("/feed bb", 6, 8) == ["bbcnews"]

    feeds.add("c4", "https://example.test/c4")

    assert shell.completions("/feed ", 6, 6) == [
        "bbcnews",
        "c4",
    ]

    feeds.remove("bbcnews")

    assert shell.completions("/feed ", 6, 6) == ["c4"]
    assert shell.completions("/feed bb", 6, 8) == []


def test_the_completer_answers_one_candidate_at_a_time(
    monkeypatch,
    tmp_path: Path,
):
    """
    readline asks the same question again until it is told there is no more,
    and what it asks about is the line on screen.
    """

    keep(
        monkeypatch,
        tmp_path,
        "bbcnews",
        "c4",
    )

    editor = Readline("/feed ", 6, 6)

    monkeypatch.setattr(shell, "readline", editor)

    complete = shell.feed_completer()

    assert complete("", 0) == "bbcnews"
    assert complete("", 1) == "c4"
    assert complete("", 2) is None


def test_the_prompt_binds_tab_to_the_completion(
    monkeypatch,
    tmp_path: Path,
):
    """
    A completion nobody can reach is the feature missing: the prompt hands
    the line editor a completer and tells it that TAB is what calls it.
    """

    keep(
        monkeypatch,
        tmp_path,
        "bbcnews",
    )

    editor = Readline("/feed b", 6, 7)

    monkeypatch.setattr(shell, "readline", editor)
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt: "/feed b",
    )

    assert shell.typed_line(shell.PROMPT) == "/feed b"

    assert editor.bindings == ["tab: complete"]
    assert editor.completer("b", 0) == "bbcnews"
    assert editor.completer("b", 1) is None


def kept(
    queue: caching.Caching,
    key: str,
    work,
) -> None:
    """
    One item asked for, with a title these do not care about.
    """

    queue.ask(key, "An episode", work)


def test_a_line_the_cache_work_has_to_say_is_said_over_the_prompt(capsys):
    """
    The prompt is the screen's owner between commands, so the lines a shell's
    commands asked to keep are said there - with the prompt taken back first
    and put back afterwards, because the user is about to type on it.
    """

    jobs = caching.Caching()

    kept(jobs, "one", lambda: background.say("    Cached: /tmp/one.mp3"))

    told: list[str] = []

    def read(prompt: str) -> str | None:
        # Long enough for a look at what the cache work has to say.
        time.sleep(0.6)
        return "/quit"

    assert shell.read_command(read, told.append, jobs) == "/quit"

    written = capsys.readouterr().out

    assert "    Cached: /tmp/one.mp3" in written
    assert written.endswith(shell.PROMPT)


def test_leaving_waits_for_an_item_still_being_kept():
    """
    The thread goes with the process, so leaving while an item is being kept
    would drop it: the shell says so and waits, and what the work says on the
    way out is said before the prompt is gone for good.
    """

    jobs = caching.Caching()

    release = threading.Event()
    said = threading.Event()

    def work() -> None:
        release.wait(timeout=5)
        background.say("    Cached: /tmp/one.mp3")
        said.set()

    kept(jobs, "one", work)

    told: list[str] = []

    def leave() -> int:
        # The item finishes while the shell is on its way out.
        threading.Timer(0.1, release.set).start()
        return shell.leave(jobs, told.append)

    told.append(str(leave()))

    assert told[0] == ""
    assert "Still keeping an item in the cache" in told[1]
    assert "    Cached: /tmp/one.mp3" in told
    assert said.is_set()


def test_leaving_an_idle_shell_says_nothing_about_keeping():
    jobs = caching.Caching()
    told: list[str] = []

    assert shell.leave(jobs, told.append) == 0

    assert told == []


def test_the_shell_says_what_a_command_left_to_say():
    """
    A command that leaves the shell with lines to say - because the item it
    asked to keep landed while the next command was being typed - has them
    said before that command runs.
    """

    jobs = caching.Caching()
    kept(jobs, "one", lambda: background.say("    Cached: /tmp/one.mp3"))

    jobs.wait(5)

    session = Shell("/quit")

    assert session.run(jobs) == 0

    assert "    Cached: /tmp/one.mp3" in session.told
