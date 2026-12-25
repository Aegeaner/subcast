"""The cached podcast episodes a run can list and play again."""

from __future__ import annotations

import os
import time
from pathlib import Path

from subcast import cached, config, listing, meta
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


def test_only_podcast_sources_are_listed(
    monkeypatch,
    tmp_path: Path,
):
    """
    The cache also holds radio programmes and videos; those are not
    podcasts and do not belong in this list.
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

    assert [entry.key for entry in cached.entries()] == ["one"]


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
    assert media.duration == 300.0
    assert media.show == "Example Podcast"
    assert media.published == PUBLISHED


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
