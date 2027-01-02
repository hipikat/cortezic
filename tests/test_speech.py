"""A participant can keep a log before there is anyone to talk to."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from cortez.profiles import create_participant, create_profile
from cortez.speech import say, speech_log


def test_log_survives_a_new_connection_and_an_introduction(tmp_path: Path) -> None:
    path = tmp_path / "core.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        cleo = create_participant(db, kind="agent")
        ellis = create_participant(db, kind="human")
        assert speech_log(db, cleo.id) == ()
        words = "  Wait…\nWhat if the last train leaves at midnight?  "
        first = say(db, cleo.id, words)
        assert first.speaker_id == cleo.id
        assert first.content == words
        assert first.into is None and first.addressing == frozenset()
        assert datetime.fromisoformat(first.recorded_at).tzinfo == UTC

        other = say(db, ellis.id, "Look up the timetable.")
        again = say(db, cleo.id, words, into=None, addressing=set())
        assert first.id != again.id
        create_profile(db, participant_id=cleo.id, name="Cleo Verso")
        db.commit()

    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        assert speech_log(db, cleo.id) == (first, again)
        assert speech_log(db, ellis.id) == (other,)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"into": "room"},
        {"into": ""},
        {"addressing": {"somebody"}},
        {"addressing": None},
        {"addressing": ""},
        {"addressing": []},
    ],
)
def test_invalid_routing_never_becomes_private_speech(kwargs: dict[str, Any]) -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        who = create_participant(db, kind="human")
        with pytest.raises((TypeError, ValueError)):
            say(db, who.id, "Hello", **kwargs)
        assert speech_log(db, who.id) == ()


def test_no_implicit_speaker_or_recipient() -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        who = create_participant(db, kind="agent")
        with pytest.raises(KeyError):
            say(db, "missing", "Hello")
        with pytest.raises(KeyError):
            speech_log(db, "missing")
        with pytest.raises(ValueError):
            say(db, who.id, "Hello", addressing={who.id})
        assert speech_log(db, who.id) == ()


@pytest.mark.parametrize("value", [None, 42, b"Hello"])
def test_speech_requires_text(value: Any) -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        who = create_participant(db, kind="human")
        with pytest.raises(TypeError):
            say(db, who.id, value)
        assert speech_log(db, who.id) == ()


@pytest.mark.parametrize("text", ["", "\n\u2003", "two\0parts"])
def test_invalid_text_leaves_the_log_empty(text: str) -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        who = create_participant(db, kind="human")
        with pytest.raises(ValueError):
            say(db, who.id, text)
        assert speech_log(db, who.id) == ()


def test_a_reader_cannot_see_uncommitted_speech(tmp_path: Path) -> None:
    path = tmp_path / "core.sqlite3"
    with (
        closing(sqlite3.connect(path)) as writer,
        closing(sqlite3.connect(path)) as reader,
    ):
        who = create_participant(writer, kind="human")
        writer.commit()
        reader.execute("PRAGMA query_only = ON")
        assert speech_log(reader, who.id) == ()
        first = say(writer, who.id, "Before breakfast.")
        assert speech_log(reader, who.id) == ()
        writer.commit()
        say(writer, who.id, "After breakfast.")
        assert speech_log(reader, who.id) == (first,)
        writer.rollback()
        assert speech_log(writer, who.id) == (first,)


def test_two_writers_append_without_losing_the_first_remark(tmp_path: Path) -> None:
    path = tmp_path / "core.sqlite3"
    with (
        closing(sqlite3.connect(path)) as a,
        closing(sqlite3.connect(path, timeout=0)) as b,
    ):
        who = create_participant(a, kind="agent")
        a.commit()
        a.execute("BEGIN IMMEDIATE")
        first = say(a, who.id, "First.")
        with pytest.raises(sqlite3.OperationalError) as busy:
            say(b, who.id, "Second.")
        assert busy.value.sqlite_errorcode == sqlite3.SQLITE_BUSY
        a.commit()
        second = say(b, who.id, "Second.")
        b.commit()
        assert speech_log(a, who.id) == (first, second)
