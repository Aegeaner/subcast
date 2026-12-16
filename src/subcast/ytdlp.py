"""What a YouTube extraction needs from yt-dlp, and from mpv's own yt-dlp.

YouTube refuses an anonymous extraction from a host it takes for a bot with
"Sign in to confirm you're not a bot", so a run can name browser or file
cookies. Its player also solves a JavaScript challenge with a solver yt-dlp
fetches as a remote component. Both yt-dlp and the yt-dlp run mpv starts for
itself accept the same options, so one setting reaches every extraction a
run makes: listing, resolve, captions, downloads, live capture and playback.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

# The yt-dlp options every YouTube extraction carries, whatever its URL.
REMOTE_COMPONENTS = (
    "--remote-components",
    "ejs:github",
)

# The same component as mpv's ytdl-raw-options key/value pair, appended so a
# user's own ytdl-raw-options survive.
MPV_REMOTE_COMPONENTS = "--ytdl-raw-options-add=remote-components=ejs:github"

# The browser a run reads YouTube cookies from unless a command-line
# option or the environment names another source.
DEFAULT_BROWSER = "brave"

# How a run without the command-line options names its cookies, which is
# what the shell - opened with no arguments - reads.
FROM_BROWSER_ENVIRONMENT = "SUBSCAST_COOKIES_FROM_BROWSER"
FILE_ENVIRONMENT = "SUBSCAST_COOKIES"


@dataclass(frozen=True)
class Cookies:
    """
    Where an extraction finds its cookies, or nowhere.
    """

    from_browser: str | None = None
    file: str | None = None

    def yt_dlp_arguments(self) -> list[str]:
        """
        The options a yt-dlp command carries for these cookies.
        """

        if self.from_browser:
            return [
                "--cookies-from-browser",
                self.from_browser,
            ]

        if self.file:
            return [
                "--cookies",
                str(Path(self.file).expanduser()),
            ]

        return []

    def mpv_arguments(self) -> list[str]:
        """
        The options mpv carries so the yt-dlp it starts uses the same
        cookies.
        """

        if self.from_browser:
            return [f"--ytdl-raw-options-add=cookies-from-browser={self.from_browser}"]

        if self.file:
            return [f"--ytdl-raw-options-add=cookies={Path(self.file).expanduser()}"]

        return []


def from_environment() -> Cookies:
    """
    What the environment names, a browser before a file, or the default
    browser when neither names a source.
    """

    browser = os.environ.get(
        FROM_BROWSER_ENVIRONMENT,
        "",
    ).strip()

    if browser:
        return Cookies(from_browser=browser)

    file = os.environ.get(
        FILE_ENVIRONMENT,
        "",
    ).strip()

    if file:
        return Cookies(file=file)

    return Cookies(from_browser=DEFAULT_BROWSER)


def from_args(
    args,
) -> Cookies:
    """
    What this command asked for, or what the environment names when the
    command did not say.
    """

    from_browser = getattr(
        args,
        "cookies_from_browser",
        None,
    )

    if from_browser:
        return Cookies(from_browser=from_browser)

    file = getattr(
        args,
        "cookies",
        None,
    )

    if file:
        return Cookies(file=file)

    return from_environment()


_active: Cookies | None = None


def active() -> Cookies:
    """
    The cookies every extraction in this run should carry.
    """

    return _active if _active is not None else from_environment()


@contextmanager
def using(
    selected: Cookies,
) -> Iterator[None]:
    """
    Make `selected` the run's cookies while a command runs, including in
    the threads and subprocesses it starts.
    """

    global _active

    previous = _active

    _active = selected

    try:
        yield

    finally:
        _active = previous


def yt_dlp_arguments() -> list[str]:
    """
    The options every yt-dlp command carries.
    """

    return [
        *REMOTE_COMPONENTS,
        *active().yt_dlp_arguments(),
    ]


def mpv_arguments() -> list[str]:
    """
    The options every mpv run that hands its page to yt-dlp carries.
    """

    return [
        MPV_REMOTE_COMPONENTS,
        *active().mpv_arguments(),
    ]
