"""What a run's YouTube extractions are told about cookies and the solver."""

from __future__ import annotations

import argparse
from pathlib import Path

from subcast import ytdlp


def test_brave_cookies_are_the_default(monkeypatch):
    monkeypatch.delenv(ytdlp.FROM_BROWSER_ENVIRONMENT, raising=False)
    monkeypatch.delenv(ytdlp.FILE_ENVIRONMENT, raising=False)

    assert ytdlp.yt_dlp_arguments() == [
        "--remote-components",
        "ejs:github",
        "--cookies-from-browser",
        "brave",
    ]
    assert ytdlp.mpv_arguments() == [
        "--ytdl-raw-options-add=remote-components=ejs:github",
        "--ytdl-raw-options-add=cookies-from-browser=brave",
    ]


def test_no_cookies_can_still_be_asked_for():
    assert ytdlp.Cookies().yt_dlp_arguments() == []
    assert ytdlp.Cookies().mpv_arguments() == []


def test_a_browser_from_the_environment_serves_both_yt_dlp_and_mpv(monkeypatch):
    monkeypatch.setenv(ytdlp.FROM_BROWSER_ENVIRONMENT, "firefox:default")

    assert ytdlp.yt_dlp_arguments() == [
        "--remote-components",
        "ejs:github",
        "--cookies-from-browser",
        "firefox:default",
    ]
    assert ytdlp.mpv_arguments() == [
        "--ytdl-raw-options-add=remote-components=ejs:github",
        "--ytdl-raw-options-add=cookies-from-browser=firefox:default",
    ]


def test_a_cookie_file_expands_the_home_directory(monkeypatch):
    monkeypatch.setenv(ytdlp.FILE_ENVIRONMENT, "~/youtube-cookies.txt")

    expanded = str(Path("~/youtube-cookies.txt").expanduser())

    assert ytdlp.yt_dlp_arguments()[-2:] == [
        "--cookies",
        expanded,
    ]
    assert ytdlp.mpv_arguments()[-1] == (f"--ytdl-raw-options-add=cookies={expanded}")


def test_a_command_line_option_wins_over_the_environment(monkeypatch):
    monkeypatch.setenv(ytdlp.FROM_BROWSER_ENVIRONMENT, "firefox")

    selected = ytdlp.from_args(
        argparse.Namespace(
            cookies="fixtures/cookies.txt",
            cookies_from_browser=None,
        )
    )

    assert selected == ytdlp.Cookies(file="fixtures/cookies.txt")
    assert selected.yt_dlp_arguments() == [
        "--cookies",
        "fixtures/cookies.txt",
    ]


def test_using_selects_cookies_for_the_run_and_puts_them_back(monkeypatch):
    monkeypatch.setenv(ytdlp.FROM_BROWSER_ENVIRONMENT, "firefox")

    with ytdlp.using(ytdlp.Cookies(from_browser="brave")):
        assert ytdlp.active() == ytdlp.Cookies(from_browser="brave")

    assert ytdlp.active() == ytdlp.Cookies(from_browser="firefox")
