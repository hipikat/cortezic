"""The core profile contract works without a launcher or a home directory."""

import sqlite3
from contextlib import closing

import pytest
from cortez import profiles
from cortez.profiles import Profile, create_profile, get_profile


def test_a_participant_can_outlive_an_introduction() -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        who = profiles.create_participant(db, kind="human")
        assert who.kind == "human"
        assert profiles.get_participant(db, who.id) == who
        assert profiles.get_participant(db, "unknown") is None
        assert get_profile(db, who.id) is None

        profile = create_profile(db, participant_id=who.id, pronouns="they/them")
        assert profile == Profile(who.id, pronouns="they/them")
        assert get_profile(db, who.id) == profile
        db.execute("DELETE FROM profile WHERE participant_id = ?", (who.id,))
        assert get_profile(db, who.id) is None
        assert profiles.get_participant(db, who.id) == who


def test_rename_keeps_identity_and_introduction() -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        words = "  Cleo’s question\nWhy didn't we do this?  "
        who = profiles.create_participant(db, kind="agent").id
        create_profile(db, participant_id=who, name="Cleo", introduction=words)
        db.execute(
            "UPDATE profile SET name = 'Cleo Verso' WHERE participant_id = ?", (who,)
        )
        assert get_profile(db, who) == Profile(
            who, name="Cleo Verso", introduction=words
        )
        assert profiles.get_participant(db, who) == profiles.Participant(who, "agent")
        assert get_profile(db, "Cleo Verso") is None


def test_blank_name_cannot_replace_a_valid_name() -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        agent = profiles.create_participant(db, kind="agent")
        with pytest.raises(sqlite3.IntegrityError):
            create_profile(db, participant_id=agent.id, name=" ")
        cleo = create_profile(db, participant_id=agent.id, name="Cleo\u2003Verso")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE profile SET name = ?", ("\t\u00a0\u2003",))
        assert get_profile(db, agent.id) == cleo


def test_profile_constraints_and_caller_rollback() -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE marker (value TEXT)")
        db.execute("INSERT INTO marker VALUES ('pending')")
        agent = profiles.create_participant(db, kind="agent")
        cleo = create_profile(db, participant_id=agent.id, name="Cleo")
        with pytest.raises(sqlite3.IntegrityError):
            create_profile(db, participant_id=cleo.participant_id, address="C")
        with pytest.raises(sqlite3.IntegrityError):
            create_profile(db, participant_id="missing", address="C")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO participant (kind) VALUES ('guest')")
        assert get_profile(db, cleo.participant_id) == cleo
        assert db.execute("SELECT value FROM marker").fetchall() == [("pending",)]
        db.rollback()
        assert db.execute("SELECT value FROM marker").fetchall() == []


def test_profile_creation_respects_native_autocommit() -> None:
    with closing(sqlite3.connect(":memory:", autocommit=True)) as db:
        agent = profiles.create_participant(db, kind="agent")
        create_profile(db, participant_id=agent.id, name="Cleo")
        assert not db.in_transaction


@pytest.mark.parametrize("blank", ["", "\t\u00a0\u2003", "a\x00b"])
def test_omitted_fields_are_optional_but_invalid_values_are_rejected(
    blank: str,
) -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        who = profiles.create_participant(db, kind="human")
        for field in ("address", "pronouns", "introduction"):
            with pytest.raises(ValueError):
                create_profile(db, participant_id=who.id, **{field: blank})
        assert get_profile(db, who.id) is None
