"""The caption block we draw ourselves at the bottom of the terminal."""

from __future__ import annotations

from pathlib import Path

from subcast import captionbar, player, ytdlp
from subcast.subtitles import PendingSubtitles, Prepared


def test_the_caption_block_saves_a_position_quit_before_the_save_interval(
    monkeypatch,
    tmp_path,
):
    """
    A short item or a quit mid-item still resumes where it stopped: the
    loop's last reading is written on the way out, not only every few
    seconds.
    """

    class Process:
        looks = 0
        returncode = 0

        def poll(self):
            self.looks += 1

            return None if self.looks == 1 else 0

        def wait(self):
            return 0

        def terminate(self):
            pass

    class Client:
        commands: list[tuple[str, ...]] = []

        def get(self, name):
            return {
                "time-pos": 2.0,
                "duration": 100.0,
                "eof-reached": False,
                "mute": False,
            }.get(name)

        def command(self, *command):
            self.commands.append(command)

            return None

        def close(self):
            pass

    client = Client()

    monkeypatch.setattr(captionbar, "connect", lambda path: client)
    monkeypatch.setattr(captionbar, "terminal_size", lambda: (80, 24))
    monkeypatch.setattr(captionbar, "draw", lambda *args, **kwargs: "")
    monkeypatch.setattr(player.time, "sleep", lambda seconds: None)

    positions = player.Positions(tmp_path / "abc123")

    captionbar._follow(
        Process(),
        tmp_path / "mpv.sock",
        PendingSubtitles.finished(
            Prepared(
                srt_path=Path("/tmp/example.srt"),
                chapters_path=None,
                cues=[],
                segments=[],
            )
        ),
        1,
        positions=positions,
    )

    assert player.Positions(tmp_path / "abc123").start == 2.0
    assert ("keybind", player.BACK_KEY, "quit") in client.commands


def test_the_terminal_caption_player_hands_mpv_the_runs_cookies(
    monkeypatch,
    tmp_path,
):
    class Process:
        def poll(self):
            return 0

        def wait(self):
            return 0

        def terminate(self):
            pass

    commands: list[list[str]] = []

    monkeypatch.setattr(captionbar, "mpv_path", lambda: "mpv")
    monkeypatch.setattr(captionbar, "socket_directory", lambda: tmp_path)
    monkeypatch.setattr(
        captionbar.subprocess,
        "Popen",
        lambda command: commands.append(command) or Process(),
    )
    monkeypatch.setattr(captionbar, "_follow", lambda *args, **kwargs: 0)

    with ytdlp.using(ytdlp.Cookies(from_browser="firefox")):
        captionbar._play_once(
            Path("/tmp/example.mp3"),
            None,
            None,
            1,
            True,
            None,
        )

    assert "--ytdl-raw-options-add=cookies-from-browser=firefox" in commands[0]


def test_frame_shows_the_segment_title_above_the_dialogue():
    cues = [
        (10.0, 14.0, "Good morning and welcome to the programme."),
    ]
    segments = [
        (0.0, 12.0, "Weather Forecast"),
        (12.0, 20.0, "8am News Bulletin"),
    ]

    title, history, current = captionbar.frame(cues, segments, 11.0, width=30)

    assert title == "Weather Forecast"
    assert history == []
    assert current == [
        "Good morning and welcome to",
        "the programme.",
    ]


def test_frame_is_empty_while_nothing_is_playing():
    assert captionbar.frame([], [], 5.0, width=42) == ("", [], [])


def test_frame_caps_the_dialogue_at_two_lines():
    rambling = " ".join(["word"] * 40)

    _, _, current = captionbar.frame(
        [(0.0, 9.0, rambling)],
        [],
        1.0,
        width=42,
    )

    assert len(current) == captionbar.CURRENT_LINES


def test_draw_paints_the_bottom_rows_without_scrolling():
    screen = captionbar.draw(
        "8am News Bulletin",
        [],
        ["Good morning again, you're listening to Example Show"],
        rows=30,
        columns=100,
    )

    first_row = 30 - captionbar.BLOCK_ROWS + 1

    assert f"\x1b[{first_row};1H" in screen
    assert "8am News Bulletin" in screen
    assert "Good morning again, you're listening to Example Show" in screen

    # A newline on the last row would scroll the screen out from under
    # the playback, and the cursor has to come back where it was.
    assert "\n" not in screen
    assert screen.count(captionbar.SAVE_CURSOR) == 1
    assert screen.endswith(captionbar.RESTORE_CURSOR)


def test_draw_marks_muted_playback():
    screen = captionbar.draw(
        "8am News Bulletin",
        [],
        [],
        rows=30,
        columns=100,
        muted=True,
    )

    assert captionbar.MUTED_MARK in screen


def test_draw_keeps_lines_inside_the_terminal():
    screen = captionbar.draw(
        "t" * 120,
        [],
        [],
        rows=30,
        columns=40,
    )

    assert "t" * 39 in screen
    assert "t" * 40 not in screen


def test_scaled_lines_are_sent_through_the_sizing_protocol():
    screen = captionbar.draw(
        "8am News Bulletin",
        [],
        ["Good morning again"],
        rows=30,
        columns=100,
        scale=2,
    )

    assert captionbar.scaled_text("abc", 2) == "\x1b]66;s=2;abc\x07"
    assert captionbar.scaled_text("abc", 1) == "abc"
    assert "\x1b]66;s=2;8am News Bulletin\x07" in screen


def test_scaled_lines_occupy_and_clear_both_of_their_rows():
    screen = captionbar.draw(
        "Title",
        [],
        ["caption"],
        rows=30,
        columns=100,
        scale=2,
    )

    first_row = 30 - captionbar.BLOCK_ROWS * 2 + 1

    # every row of every line is cleared before it is written
    for offset in range(captionbar.BLOCK_ROWS * 2):
        assert f"\x1b[{first_row + offset};1H\x1b[2K" in screen

    # the title row, then the caption two rows below it
    assert f"\x1b[{first_row};1H" in screen
    assert f"\x1b[{first_row + 2};1H" in screen


def test_scaled_lines_hold_half_as_many_characters():
    screen = captionbar.draw(
        "t" * 100,
        [],
        [],
        rows=30,
        columns=80,
        scale=2,
    )

    assert "t" * 39 in screen
    assert "t" * 40 not in screen


def test_scale_is_capped_by_the_space_available():
    # the block needs BLOCK_ROWS rows for every step up in size
    assert (
        captionbar.effective_scale(3, rows=captionbar.BLOCK_ROWS * 2, columns=200) == 2
    )
    assert captionbar.effective_scale(3, rows=captionbar.BLOCK_ROWS, columns=200) == 1
    # and a line still has to be worth reading
    assert captionbar.effective_scale(3, rows=40, columns=40) == 2
    assert captionbar.effective_scale(3, rows=40, columns=20) == 1
    assert captionbar.effective_scale(1, rows=40, columns=200) == 1


def test_captions_fill_the_window():
    # one cell of margin, so a line cannot wrap into the next row
    assert captionbar.caption_width(80, scale=1) == 79
    assert captionbar.caption_width(160, scale=1) == 159
    assert captionbar.caption_width(400, scale=1) == 399


def test_caption_width_accounts_for_scaled_text():
    # at 2x each character takes two cells, so half as many fit
    assert captionbar.caption_width(160, scale=2) == 79
    assert captionbar.caption_width(120, scale=2) == 59


def test_caption_width_never_goes_below_a_readable_line():
    assert captionbar.caption_width(10, scale=1) == captionbar.MIN_COLUMNS


def test_terminal_size_asks_the_terminal_not_the_environment(
    monkeypatch,
):
    """A resized window must win over stale COLUMNS/LINES."""

    monkeypatch.setenv("COLUMNS", "40")
    monkeypatch.setenv("LINES", "10")
    monkeypatch.setattr(
        captionbar.os,
        "get_terminal_size",
        lambda fd: captionbar.os.terminal_size((163, 47)),
    )

    assert captionbar.terminal_size() == (163, 47)


def test_terminal_size_falls_back_to_the_environment(monkeypatch):
    monkeypatch.setenv("COLUMNS", "132")
    monkeypatch.setenv("LINES", "43")

    def no_terminal(fd):
        raise OSError("not a terminal")

    monkeypatch.setattr(
        captionbar.os,
        "get_terminal_size",
        no_terminal,
    )

    assert captionbar.terminal_size() == (132, 43)


def test_the_block_still_spans_the_window_when_text_is_scaled():
    """At 2x each character takes two cells, but the line still reaches the edge."""

    for columns in (60, 105, 160, 400):
        scale = captionbar.effective_scale(
            captionbar.DEFAULT_SCALE,
            rows=60,
            columns=columns,
        )
        width = captionbar.caption_width(columns, scale)

        assert scale >= 1
        assert width == max(columns // scale - 1, captionbar.MIN_COLUMNS)


def test_resizing_erases_the_previous_block():
    """The block moves with the window; where it was must be wiped."""

    old = captionbar.clear_block(rows=24, columns=80, scale=1)
    first_old_row = 24 - captionbar.BLOCK_ROWS + 1

    for offset in range(captionbar.BLOCK_ROWS):
        assert f"\x1b[{first_old_row + offset};1H\x1b[2K" in old

    # a scaled block occupies more rows and clears all of them
    scaled = captionbar.clear_block(rows=40, columns=200, scale=3)
    first_scaled_row = 40 - captionbar.BLOCK_ROWS * 3 + 1

    for offset in range(captionbar.BLOCK_ROWS * 3):
        assert f"\x1b[{first_scaled_row + offset};1H\x1b[2K" in scaled


def test_the_previous_line_lingers_until_the_next_one_replaces_it():
    cues = [
        (0.0, 2.0, "Good morning and welcome to the programme."),
        (2.0, 5.0, "More news after this."),
    ]
    segments: list[tuple[float, float, str]] = []

    _, history, current = captionbar.frame(cues, segments, 3.0, width=42)

    assert history == ["Good morning and welcome to the programme."]
    assert current == ["More news after this."]


def test_a_long_current_line_keeps_only_the_tail_of_the_previous_one():
    cues = [
        (0.0, 2.0, "The harbour tunnel is closed this morning."),
        (2.0, 6.0, "And the rest of this morning's news is after the break."),
    ]

    _, history, current = captionbar.frame(cues, [], 3.0, width=30)

    assert len(current) == captionbar.CURRENT_LINES
    assert len(history) == captionbar.CAPTION_LINES - len(current)
    assert history == ["this morning."]


def test_the_block_is_the_same_height_whatever_is_showing():
    cues = [
        (0.0, 2.0, "Short."),
        (2.0, 6.0, "A much longer line of dialogue that has to wrap twice over."),
    ]

    for position in (1.0, 3.0):
        _, history, current = captionbar.frame(cues, [], position, width=28)
        assert len(history) + len(current) <= captionbar.CAPTION_LINES


def test_history_is_drawn_dimmer_than_what_is_being_said():
    screen = captionbar.draw(
        "8am News Bulletin",
        ["the previous line"],
        ["the current line"],
        rows=30,
        columns=100,
    )

    assert (f"{captionbar.HISTORY_COLOUR}the previous line") in screen

    assert (f"{captionbar.CAPTION_COLOUR}the current line") in screen


def test_the_clock_reads_as_minutes_and_seconds():
    assert captionbar.clock(0) == "0:00"
    assert captionbar.clock(75.4) == "1:15"
    assert captionbar.clock(3725) == "1:02:05"
    # a stream that reports a position before the start must not read as
    # a negative one
    assert captionbar.clock(-3) == "0:00"


def test_progress_shows_how_far_in_and_how_long():
    row = captionbar.progress_line(754.0, 3725.0, width=60)

    # 12:34 through a 1:02:05 episode
    assert row.startswith("12:34 / 1:02:05")
    assert row.endswith("20%")

    # the bar takes the space the two times leave, and nothing more
    assert len(row) == 60


def test_the_bar_fills_as_the_playback_advances():
    start = captionbar.progress_line(0.0, 600.0, width=60)
    end = captionbar.progress_line(600.0, 600.0, width=60)

    assert "█" not in start
    assert "░" in start

    assert "░" not in end
    assert "█" in end


def test_a_length_mpv_does_not_know_shows_the_position_alone():
    # a live stream: mpv reports no duration at all
    assert captionbar.progress_line(95.0, None, width=60) == "1:35"
    assert captionbar.progress_line(95.0, 0.0, width=60) == "1:35"


def test_a_narrow_window_gets_the_times_without_a_bar():
    row = captionbar.progress_line(
        30.0,
        60.0,
        width=captionbar.MIN_COLUMNS,
    )

    assert "█" not in row
    assert row == "0:30 / 1:00  50%"


def test_the_clock_is_drawn_on_the_bottom_row_of_the_block():
    screen = captionbar.draw(
        "8am News Bulletin",
        ["the previous line"],
        ["the current line"],
        rows=30,
        columns=100,
        progress="12:34 / 1:02:05",
    )

    bottom_row = 30 - captionbar.PROGRESS_ROWS + 1

    assert (
        f"\x1b[{bottom_row};1H{captionbar.PROGRESS_COLOUR}12:34 / 1:02:05"
    ) in screen
