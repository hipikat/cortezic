"""A participant's own speech log. Callers control the SQLite transaction."""

import sqlite3
from dataclasses import dataclass, field
from importlib.resources import files

from .profiles import get_participant

_SCHEMA = files("cortez").joinpath("speech.sql").read_text(encoding="utf-8")


@dataclass(frozen=True, slots=True)
class Utterance:
    """One recorded act of speaking, even if someone repeats the same words."""

    id: str
    speaker_id: str
    content: str
    recorded_at: str
    # These are properties of every entry in self_speech.
    into: None = field(default=None, init=False)
    addressing: frozenset[str] = field(default=frozenset(), init=False)


def say(
    db: sqlite3.Connection,
    speaker_id: str,
    content: str,
    *,
    into: None = None,
    addressing: set[str] | frozenset[str] = frozenset(),
) -> Utterance:
    """Record the speaker's exact words without delivering them to anyone.

    Only an existing participant may speak. A destination or any addressee
    is an error, even if the speaker addresses themselves.
    """
    if into is not None:
        raise ValueError("Only into=None is supported")
    if not isinstance(addressing, (set, frozenset)):
        raise TypeError("addressing must be a set")
    if addressing:
        raise ValueError("Only an empty set of addressees is supported")
    if not isinstance(content, str):
        raise TypeError("Speech must be text")
    if not content.strip() or "\0" in content:
        raise ValueError("Speech cannot be blank or contain NUL")
    if get_participant(db, speaker_id) is None:
        raise KeyError(speaker_id)

    db.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_FKEY, True)
    db.execute(_SCHEMA)
    db.execute(
        "CREATE INDEX IF NOT EXISTS self_speech_by_speaker ON self_speech(speaker_id, position)"
    )
    row = db.execute(
        "INSERT INTO self_speech (speaker_id, content) VALUES (?, ?) "
        "RETURNING id, speaker_id, content, recorded_at",
        (speaker_id, content),
    ).fetchone()
    return Utterance(*row)


def speech_log(db: sqlite3.Connection, speaker_id: str) -> tuple[Utterance, ...]:
    """Read one participant's words in recording order, including an empty log."""
    if get_participant(db, speaker_id) is None:
        raise KeyError(speaker_id)
    # A participant can have a log before anyone has made the first write.
    if (
        db.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='self_speech'"
        ).fetchone()
        is None
    ):
        return ()
    rows = db.execute(
        "SELECT id, speaker_id, content, recorded_at FROM self_speech "
        "WHERE speaker_id = ? ORDER BY position",
        (speaker_id,),
    )
    return tuple(Utterance(*row) for row in rows)
