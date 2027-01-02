"""The cached items a run can list, play and delete."""

from __future__ import annotations

import os
import time
from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console

from subcast import cached, config, listing, meta, player, subtitles, ui
from subcast.sources import Media

PUBLISHED = 1789812000.0


def in_cache(
    monkeypatch,
    tmp_path: Path,
) -> Path:
    monkeypatch.setattr(
        config,
        "CACHE_DIR",
        tmp_path,
    )

    return tmp_path


def episode(
    cache: Path,
    source: str,
    key: str,
    title: str,
    show: str = "Example Podcast",
    published: float | None = PUBLISHED,
    days_ago: float = 0,
) -> Path:
    """
    A cached item with its transcript and metadata, last used `days_ago`
    days ago.
    """

    directory = cache / source

    directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    cues = directory / f"{key}.cues.json"

    cues.write_text(
        "[]",
        encoding="utf-8",
    )

    (directory / f"{key}{config.KEPT_SUFFIX}").write_text(
        "",
        encoding="utf-8",
    )

    audio = directory / f"{key}.mp3"

    audio.write_bytes(b"audio")

    meta.remember(
        Media(
            source=source,
            key=key,
            title=title,
            url=f"https://example.test/{key}.mp3",
            kind="audio",
            duration=300.0,
            stream=False,
            show=show,
            published=published,
        )
    )

    if days_ago:
        stamp = time.time() - days_ago * 24 * 60 * 60

        for path in directory.glob(f"{key}.*"):
            os.utime(path, (stamp, stamp))

    return cues


def test_a_cached_podcast_names_its_show_and_publish_date(
    monkeypatch,
    tmp_path: Path,
):
    cache = in_cache(monkeypatch, tmp_path)

    episode(
        cache,
        "podcast",
        "clip-1",
        "Episode One",
    )

    found = cached.entries()

    assert len(found) == 1
    assert found[0].source == "podcast"
    assert found[0].key == "clip-1"
    assert found[0].title == "Episode One"
    assert found[0].show == "Example Podcast"
    assert found[0].published == PUBLISHED
    assert cached.date_text(found[0].published) == "2026-09-19"


def test_an_item_past_its_cache_lifetime_is_not_listed(
    monkeypatch,
    tmp_path: Path,
):
    cache = in_cache(monkeypatch, tmp_path)

    episode(
        cache,
        "podcast",
        "old",
        "Expired",
        days_ago=9,
    )
    episode(
        cache,
        "podcast",
        "fresh",
        "Still here",
        days_ago=1,
    )

    assert [entry.key for entry in cached.entries()] == ["fresh"]


def test_an_item_only_cached_while_playing_is_not_listed(
    monkeypatch,
    tmp_path: Path,
):
    """
    Playback leaves an item's audio and transcript in the cache just as
    `d` does, but `/cached` lists what was asked for with `d`: the marker
    is what makes an item an entry.
    """

    cache = in_cache(monkeypatch, tmp_path)

    episode(
        cache,
        "podcast",
        "played",
        "Played through",
    )

    marker = cache / "podcast" / f"played{config.KEPT_SUFFIX}"

    marker.unlink()

    assert cached.entries() == []

    cached.keep(
        Media(
            source="podcast",
            key="played",
            title="Played through",
            url="",
            kind="audio",
            stream=False,
        )
    )

    assert marker.exists()
    assert [entry.key for entry in cached.entries()] == ["played"]


def test_cached_items_from_every_known_source_are_listed(
    monkeypatch,
    tmp_path: Path,
):
    """
    An item kept with `d` belongs in the list whatever source it came
    from; a directory that is not a source is not an item's.
    """

    cache = in_cache(monkeypatch, tmp_path)

    episode(
        cache,
        "podcast",
        "one",
        "A podcast",
    )
    episode(
        cache,
        "rte",
        "two",
        "A radio programme",
    )
    episode(
        cache,
        "youtube",
        "three",
        "A video",
    )
    episode(
        cache,
        "mystery",
        "four",
        "None of the sources",
    )

    assert {entry.key for entry in cached.entries()} == {"one", "two", "three"}


def test_entries_are_ordered_by_publish_date_newest_first(
    monkeypatch,
    tmp_path: Path,
):
    cache = in_cache(monkeypatch, tmp_path)

    episode(
        cache,
        "podcast",
        "oldest",
        "Oldest",
        published=PUBLISHED - 200,
    )
    episode(
        cache,
        "podcast",
        "newest",
        "Newest",
        published=PUBLISHED,
    )
    episode(
        cache,
        "podcast",
        "middle",
        "Middle",
        published=PUBLISHED - 100,
    )

    assert [entry.key for entry in cached.entries()] == [
        "newest",
        "middle",
        "oldest",
    ]


def test_a_kept_listing_names_a_cache_that_predates_metadata(
    monkeypatch,
    tmp_path: Path,
):
    """
    A menu already saved the show and date for its entries; an item cached
    before metadata existed can still be listed from that.
    """

    cache = in_cache(monkeypatch, tmp_path)

    directory = cache / "apple"

    directory.mkdir(parents=True)

    (directory / "clip.cues.json").write_text(
        "[]",
        encoding="utf-8",
    )
    (directory / f"clip{config.KEPT_SUFFIX}").write_text(
        "",
        encoding="utf-8",
    )

    listing.save(
        "apple",
        "https://podcasts.apple.com/us/podcast/show/id1",
        None,
        [
            Media(
                source="apple",
                key="clip",
                title="From the listing",
                url="https://example.test/clip.mp3",
                kind="audio",
                duration=120.0,
                stream=False,
                show="A Show",
                published=PUBLISHED,
            )
        ],
    )

    found = cached.entries()

    assert len(found) == 1
    assert found[0].title == "From the listing"
    assert found[0].show == "A Show"
    assert found[0].published == PUBLISHED
    assert found[0].duration == 120.0


def test_an_item_whose_transcript_cannot_be_read_is_not_offered(
    monkeypatch,
    tmp_path: Path,
):
    cache = in_cache(monkeypatch, tmp_path)

    cues = episode(cache, "podcast", "broken", "Episode One")
    cues.write_text("{not json", encoding="utf-8")

    assert [entry.key for entry in cached.entries()] == []


def test_a_cached_entry_plays_as_audio_under_the_same_key(
    monkeypatch,
    tmp_path: Path,
):
    cache = in_cache(monkeypatch, tmp_path)

    episode(
        cache,
        "podcast",
        "clip-1",
        "Episode One",
    )

    media = cached.entries()[0].media()

    assert media.source == "podcast"
    assert media.key == "clip-1"
    assert media.kind == "audio"
    assert media.stream is False
    assert media.cached is True
    assert media.duration == 300.0
    assert media.show == "Example Podcast"
    assert media.published == PUBLISHED


def test_a_cached_entry_carries_the_segments_a_previous_run_placed(
    monkeypatch,
    tmp_path: Path,
):
    cache = in_cache(monkeypatch, tmp_path)

    episode(
        cache,
        "rte",
        "clip-1",
        "Episode One",
    )

    (cache / "rte" / "clip-1.segments.json").write_text(
        (
            '[{"start": 10.0, "end": 30.0, "title": "First"}, '
            '{"start": 30.0, "end": 60.0, "title": "Second"}]'
        ),
        encoding="utf-8",
    )

    media = cached.entries()[0].media()

    assert media.cached is True
    assert [
        (segment.title, segment.start, segment.duration) for segment in media.segments
    ] == [
        ("First", 10.0, 20.0),
        ("Second", 30.0, 30.0),
    ]


def test_the_chosen_number_is_the_entry_and_nothing_else():
    found = [
        cached.Entry(
            source="podcast",
            key="one",
            title="First",
            show="Show",
            published=PUBLISHED,
            duration=120.0,
            url="",
            touched=0.0,
        ),
        cached.Entry(
            source="podcast",
            key="two",
            title="Second",
            show="Show",
            published=PUBLISHED,
            duration=120.0,
            url="",
            touched=0.0,
        ),
    ]

    answers = iter(["nope", "5", "2"])
    complaints: list[str] = []

    chosen = cached.choose(
        found,
        ask=lambda prompt: next(answers),
        tell=complaints.append,
    )

    assert chosen.key == "two"
    assert complaints == [cached.COMPLAINT, cached.COMPLAINT]


def test_stopping_the_prompt_chooses_nothing():
    found = [
        cached.Entry(
            source="podcast",
            key="one",
            title="First",
            show="Show",
            published=PUBLISHED,
            duration=120.0,
            url="",
            touched=0.0,
        )
    ]

    assert cached.choose(found, ask=lambda prompt: "") is None
    assert cached.choose(found, ask=lambda prompt: "q") is None

    def ended(prompt: str) -> str:
        raise EOFError

    assert cached.choose(found, ask=ended) is None


def test_a_line_shows_the_date_show_and_title():
    entry = cached.Entry(
        source="podcast",
        key="one",
        title="Episode One",
        show="Example Podcast",
        published=PUBLISHED,
        duration=120.0,
        url="",
        touched=0.0,
    )

    line = cached.format_line(1, entry)

    assert "2026-09-19" in line
    assert "Example Podcast" in line
    assert "Episode One" in line


def test_an_entry_with_no_publish_date_says_so():
    entry = cached.Entry(
        source="podcast",
        key="one",
        title="Episode One",
        show="Example Podcast",
        published=None,
        duration=120.0,
        url="",
        touched=0.0,
    )

    assert cached.UNKNOWN_DATE in cached.format_line(1, entry)


def sample(
    *keys: str,
) -> list[cached.Entry]:
    return [
        cached.Entry(
            source="podcast",
            key=key,
            title=f"Episode {key}",
            show="Example Podcast",
            published=PUBLISHED,
            duration=120.0,
            url="",
            touched=0.0,
        )
        for key in keys
    ]


def pressed(*keys: str) -> ui.KeyReader:
    replies = iter(keys)

    def read(timeout=None) -> str | None:
        try:
            return next(replies)
        except StopIteration:
            return "q"

    return read


def text_console() -> Console:
    return Console(file=StringIO(), force_terminal=False, width=120)


def test_key_choice_plays_the_highlighted_episode():
    chosen = cached.choose_keys(
        sample("one", "two"),
        keys=pressed(ui.DOWN, ui.ENTER),
        console=text_console(),
        tell=lambda line: None,
    )

    assert chosen is not None
    assert chosen.key == "two"


def test_key_choice_returns_nothing_on_q_and_leaves_on_ctrl_c():
    assert (
        cached.choose_keys(
            sample("one"),
            keys=pressed("q"),
            console=text_console(),
            tell=lambda line: None,
        )
        is None
    )

    def interrupt(timeout=None):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        cached.choose_keys(
            sample("one"),
            keys=interrupt,
            console=text_console(),
            tell=lambda line: None,
        )


def test_choose_uses_the_key_screen_when_keys_are_given():
    chosen = cached.choose(
        sample("one", "two"),
        keys=pressed(ui.DOWN, ui.ENTER),
        console=text_console(),
        tell=lambda line: None,
    )

    assert chosen is not None
    assert chosen.key == "two"


def test_an_old_cache_names_its_show_from_the_listing_without_network(
    monkeypatch,
    tmp_path: Path,
):
    """
    Listing the cache must not make a request: an old cache is named from
    the kept listing's own URL slug instead.
    """

    cache = in_cache(monkeypatch, tmp_path)

    directory = cache / "acast"
    directory.mkdir(parents=True)
    (directory / "clip.cues.json").write_text("[]", encoding="utf-8")
    (directory / f"clip{config.KEPT_SUFFIX}").write_text("", encoding="utf-8")

    listing.save(
        "acast",
        "https://shows.acast.com/example-show",
        None,
        [
            Media(
                source="acast",
                key="clip",
                title="Episode One",
                url="https://example.test/clip.mp3",
                kind="audio",
                stream=False,
            )
        ],
    )

    calls: list[str] = []

    class Source:
        def episodes(self, url: str) -> list[Media]:
            calls.append(url)

            raise AssertionError("the cache list must not fetch a listing")

    monkeypatch.setattr(
        cached,
        "_source_for",
        lambda name: Source(),
    )

    found = cached.entries()

    assert len(found) == 1
    assert found[0].show == "Example Show"
    assert found[0].published is None
    assert "Example Show" in cached.format_line(1, found[0])
    assert calls == []


def test_a_cached_item_without_a_recorded_show_uses_the_listing_slug(
    monkeypatch,
    tmp_path: Path,
):
    """
    An item whose metadata predates the show field is named from its kept
    listing without touching the network.
    """

    cache = in_cache(monkeypatch, tmp_path)

    episode(
        cache,
        "rte",
        "clip",
        "Episode One",
        show="",
        published=None,
    )

    listing.save(
        "rte",
        "https://www.rte.ie/radio/radio1/sunday-miscellany/",
        None,
        [
            Media(
                source="rte",
                key="clip",
                title="Episode One",
                url="https://example.test/clip.mp3",
                kind="audio",
                stream=False,
            )
        ],
    )

    class Source:
        def episodes(self, url: str) -> list[Media]:
            raise AssertionError("the cache list must not fetch a listing")

    monkeypatch.setattr(
        cached,
        "_source_for",
        lambda name: Source(),
    )

    found = cached.entries()

    assert found[0].show == "Sunday Miscellany"


def test_a_listing_url_slug_names_a_show_when_the_listing_cannot_be_read(
    monkeypatch,
    tmp_path: Path,
):
    cache = in_cache(monkeypatch, tmp_path)

    directory = cache / "apple"
    directory.mkdir(parents=True)
    (directory / "clip.cues.json").write_text("[]", encoding="utf-8")
    (directory / f"clip{config.KEPT_SUFFIX}").write_text("", encoding="utf-8")

    listing.save(
        "apple",
        "https://podcasts.apple.com/us/podcast/huberman-lab/id1545953110",
        None,
        [
            Media(
                source="apple",
                key="clip",
                title="Episode One",
                url="https://example.test/clip.mp3",
                kind="audio",
                stream=False,
            )
        ],
    )

    class Source:
        def episodes(self, url: str) -> list[Media]:
            raise AssertionError("the cache list must not fetch a listing")

        def listing_title(self, url: str) -> str:
            raise AssertionError("the cache list must not fetch a listing")

    monkeypatch.setattr(
        cached,
        "_source_for",
        lambda name: Source(),
    )

    found = cached.entries()

    assert found[0].show == "Huberman Lab"


def test_a_resumed_or_played_entry_is_marked(
    monkeypatch,
    tmp_path: Path,
):
    cache = in_cache(monkeypatch, tmp_path)

    episode(cache, "podcast", "resumed", "Resumed")
    episode(cache, "podcast", "finished", "Finished")
    episode(cache, "podcast", "fresh", "Fresh")

    player.Positions(cache / "podcast" / "resumed").update(754.0, 3600.0)
    player.Positions(cache / "podcast" / "finished").update(3600.0, 3600.0)

    found = {entry.key: entry for entry in cached.entries()}

    assert found["resumed"].resume == 754.0
    assert cached.state_text(found["resumed"]) == "resume 12:34"
    assert "[resume 12:34]" in cached.format_line(1, found["resumed"])

    assert found["finished"].played is True
    assert cached.state_text(found["finished"]) == cached.PLAYED
    assert "[played]" in cached.format_line(1, found["finished"])
    assert cached.state_text(found["fresh"]) == ""
    assert "[" not in cached.format_line(1, found["fresh"])


def test_hiding_a_played_entry_keeps_its_cached_files(
    monkeypatch,
    tmp_path: Path,
):
    """
    A listened episode leaves the cached list, whether it was played to
    the end or left partway, but its audio and transcript stay in the
    cache: /feed still marks it cached and retention decides when the
    files go. An unplayed one is not hidden.
    """

    cache = in_cache(monkeypatch, tmp_path)

    episode(cache, "podcast", "finished", "Finished")
    episode(cache, "podcast", "resumed", "Resumed")
    episode(cache, "podcast", "fresh", "Fresh")

    directory = cache / "podcast"

    player.Positions(directory / "finished").mark_played()
    player.Positions(directory / "resumed").update(754.0, 3600.0)

    found = {entry.key: entry for entry in cached.entries()}

    assert cached.hide(found["finished"]) is True
    assert cached.hide(found["resumed"]) is True
    assert cached.hide(found["fresh"]) is False

    assert (directory / "finished.cues.json").exists()
    assert (directory / "finished.mp3").exists()
    assert (directory / "finished.hidden").exists()
    assert (directory / "resumed.cues.json").exists()
    assert (directory / "resumed.hidden").exists()
    assert (directory / "fresh.cues.json").exists()
    assert not (directory / "fresh.hidden").exists()
    assert [entry.key for entry in cached.entries()] == ["fresh"]
    assert subtitles.has_transcript(found["finished"].media())


def test_pressing_d_hides_a_played_entry_and_plays_what_is_left(
    monkeypatch,
    tmp_path: Path,
):
    cache = in_cache(monkeypatch, tmp_path)

    episode(
        cache,
        "podcast",
        "finished",
        "Finished",
        published=PUBLISHED,
    )
    episode(
        cache,
        "podcast",
        "fresh",
        "Fresh",
        published=PUBLISHED - 100,
    )

    directory = cache / "podcast"

    player.Positions(directory / "finished").mark_played()

    chosen = cached.choose_keys(
        cached.entries(),
        keys=pressed("d", ui.ENTER),
        console=text_console(),
        tell=lambda line: None,
    )

    assert chosen is not None
    assert chosen.key == "fresh"
    assert (directory / "finished.cues.json").exists()
    assert (directory / "finished.hidden").exists()
    assert (directory / "fresh.cues.json").exists()
    assert [entry.key for entry in cached.entries()] == ["fresh"]


def test_pressing_d_on_an_unplayed_entry_keeps_it(
    monkeypatch,
    tmp_path: Path,
):
    cache = in_cache(monkeypatch, tmp_path)

    cues = episode(cache, "podcast", "fresh", "Fresh")

    chosen = cached.choose_keys(
        cached.entries(),
        keys=pressed("d", ui.ENTER),
        console=text_console(),
        tell=lambda line: None,
    )

    assert chosen is not None
    assert chosen.key == "fresh"
    assert cues.exists()


def test_hiding_the_last_played_entry_ends_the_list(
    monkeypatch,
    tmp_path: Path,
):
    cache = in_cache(monkeypatch, tmp_path)

    cues = episode(cache, "podcast", "only", "Only")
    player.Positions(cache / "podcast" / "only").mark_played()

    chosen = cached.choose_keys(
        cached.entries(),
        keys=pressed("d"),
        console=text_console(),
        tell=lambda line: None,
    )

    assert chosen is None
    assert cues.exists()
    assert (cache / "podcast" / "only.hidden").exists()
    assert cached.entries() == []


def test_the_cached_screen_shows_the_show_and_play_state():
    console = text_console()
    rows = [
        ui.CachedRow(
            date="2026-09-19",
            show="Example Podcast",
            title="Episode One",
            state="played",
            length="2:00",
            done=True,
        )
    ]

    console.print(ui.cached_view(rows, 0))

    written = console.file.getvalue()

    assert "Example Podcast" in written
    assert "Episode One" in written
    assert "played" in written
    assert "Cached items" in written
    assert "d delete played" in written


def test_a_long_cached_title_stays_on_one_screen_row():
    console = Console(file=StringIO(), force_terminal=False, width=100)
    rows = [
        ui.CachedRow(
            date="2026-09-19",
            show="A podcast with a long name",
            title="A very long cached episode title " * 4,
            state="resume 12:34",
            length="2:00",
        )
        for _ in range(30)
    ]

    console.print(ui.cached_view(rows, 29, visible=5))

    lines = console.file.getvalue().splitlines()

    assert len([line for line in lines if "A very long cached episode" in line]) == 5
    assert len([line for line in lines if "▶" in line]) == 1
