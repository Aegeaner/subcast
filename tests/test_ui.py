"""The modern terminal UI: feed list, key navigation and rendering."""

from __future__ import annotations

from io import StringIO

from rich.console import Console

from subcast import feeds, ui


def pressed(*keys: str) -> ui.KeyReader:
    replies = iter(keys)

    def read(timeout=None) -> str | None:
        try:
            return next(replies)
        except StopIteration:
            return "q"

    return read


def text_console() -> Console:
    return Console(file=StringIO(), force_terminal=False, width=100)


def saved() -> list[feeds.Feed]:
    return [
        feeds.Feed("c4", "https://example.test/c4"),
        feeds.Feed("morning", "https://example.test/morning"),
    ]


def test_feed_menu_opens_the_highlighted_feed():
    action = ui.feed_menu(
        saved(),
        keys=pressed(ui.DOWN, ui.ENTER),
        console=text_console(),
    )

    assert action == ui.Action("feed", "morning")


def test_feed_menu_number_keys_jump_to_a_feed():
    action = ui.feed_menu(
        saved(),
        keys=pressed("K", "2", ui.ENTER),
        console=text_console(),
    )

    assert action == ui.Action("feed", "morning")


def test_feed_menu_can_enter_command_mode_or_quit():
    assert (
        ui.feed_menu(saved(), keys=pressed("/"), console=text_console()).kind
        == "command"
    )
    assert (
        ui.feed_menu(saved(), keys=pressed("q"), console=text_console()).kind == "quit"
    )

    def interrupt(timeout=None):
        raise KeyboardInterrupt

    assert ui.feed_menu(saved(), keys=interrupt, console=text_console()).kind == "quit"


def test_feed_menu_renders_the_saved_feeds_and_help_overlay():
    console = text_console()

    console.print(
        ui.feed_view(
            saved(),
            0,
            show_help=True,
            help_text="unique help overlay text",
        )
    )

    written = console.file.getvalue()

    assert "c4" in written
    assert "morning" in written
    assert "unique help overlay text" in written
