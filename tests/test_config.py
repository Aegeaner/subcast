"""Settings a run reads from the environment."""

from __future__ import annotations

import pytest

from subcast import config


def test_cache_keys_are_plain_names_without_collisions():
    """
    A source key can be a URL or a guid; cache files live directly under
    the source directory, and a key that had to be changed keeps a digest so
    two keys cannot become the same item.
    """

    assert config.cache_key("clip-1") == "clip-1"
    assert config.cache_key("00000001-0000-4000-8000-000000000001") == (
        "00000001-0000-4000-8000-000000000001"
    )

    unsafe = config.cache_key("../../etc/passwd")
    other = config.cache_key("../../etc/passwd2")

    assert "/" not in unsafe and not unsafe.startswith(".")
    assert unsafe != other
    assert config.cache_key(unsafe) == unsafe

    long_key = config.cache_key("x" * 400)

    assert len(long_key) <= config.MAX_CACHE_KEY
    assert config.cache_key(long_key) == long_key


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("7", 7),
        ("0", 0),
        ("-3", 0),
        (None, config.DEFAULT_LIST_LIMIT),
        ("", config.DEFAULT_LIST_LIMIT),
        ("half a number", config.DEFAULT_LIST_LIMIT),
    ],
)
def test_the_list_limit_can_be_set_and_falls_back(
    monkeypatch,
    value: str | None,
    expected: int,
):
    """
    A setting that cannot be read is the default, not an error: refusing
    to play over an environment variable would be worse than ignoring it.
    """

    if value is None:
        monkeypatch.delenv(
            config.LIST_LIMIT_ENVIRONMENT,
            raising=False,
        )

    else:
        monkeypatch.setenv(
            config.LIST_LIMIT_ENVIRONMENT,
            value,
        )

    assert config.list_limit() == expected
