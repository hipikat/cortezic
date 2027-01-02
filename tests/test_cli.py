"""Exercise the installed executable with a disposable home."""

import os
import select
import shutil
import sqlite3
import subprocess
import time
from contextlib import closing
from importlib.metadata import version
from pathlib import Path
from typing import Literal

import pytest


@pytest.fixture
def binary(tmp_path: Path) -> Path:
    # Only the executable travels. A native subcommand must work without Python.
    installed = shutil.which("cortez")
    assert installed
    return Path(shutil.copy2(installed, tmp_path))


def run(binary: Path, *args: str) -> subprocess.CompletedProcess[str]:
    home = str(binary.parent)
    return subprocess.run(
        [binary, *args],
        env={**os.environ, "HOME": home, "USERPROFILE": home, "PATH": ""},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=5,
    )


def test_status_never_initialises(binary: Path, tmp_path: Path) -> None:
    directory = tmp_path / ".cortez"
    missing = run(binary, "status")
    assert missing.returncode == 1
    assert "not initialised" in missing.stdout
    assert not directory.exists()

    directory.mkdir()
    ready = run(binary, "status")
    assert ready.returncode == 0
    assert "is initialised" in ready.stdout
    assert not list(directory.iterdir())


def test_status_preserves_a_file_in_the_way(binary: Path, tmp_path: Path) -> None:
    path = tmp_path / ".cortez"
    path.write_text("keep")
    result = run(binary, "status")
    assert result.returncode == 78
    assert "not a directory" in result.stderr
    assert path.read_text() == "keep"


def test_create_preserves_a_file_in_the_way(binary: Path, tmp_path: Path) -> None:
    path = tmp_path / ".cortez"
    path.write_text("keep")
    result = run(binary, "create-participant", "--kind", "agent")
    assert result.returncode == 78
    assert result.stderr and not result.stdout
    assert path.read_text() == "keep"


@pytest.mark.skipif(os.name != "posix", reason="POSIX directory permissions")
@pytest.mark.parametrize("mode", [0o500, 0o300, 0o600])
def test_status_requires_read_write_and_search(
    binary: Path, tmp_path: Path, mode: int
) -> None:
    directory = tmp_path / ".cortez"
    directory.mkdir()
    directory.chmod(mode)
    try:
        if os.access(directory, os.R_OK | os.W_OK | os.X_OK):
            pytest.skip("this account can bypass the permission restriction")
        result = run(binary, "status")
        assert result.returncode == 77
        assert ".cortez" in result.stderr
    finally:
        directory.chmod(0o700)


@pytest.mark.parametrize(
    "args",
    [
        ("stats",),
        ("status", "extra"),
        ("--unknown",),
        ("status", "--unknown"),
        ("create-participant",),
        ("create-profile",),
        ("create-profile", "--name", "Cleo"),
        ("create-profile", "--participant", "unknown"),
        ("create-profile", "--participant", "unknown", "--notes", "A note"),
    ],
)
def test_invalid_arguments_never_open_the_ui(
    binary: Path, args: tuple[str, ...]
) -> None:
    result = run(binary, *args)
    assert result.returncode == 64
    assert "Usage:" in result.stderr
    assert result.stdout == ""
    assert not (binary.parent / ".cortez").exists()


def test_invalid_participant_kind_never_initialises(binary: Path) -> None:
    result = run(binary, "create-participant", "--kind", "guest")
    assert result.returncode == 64
    assert "--kind" in result.stderr
    assert not result.stdout and not (binary.parent / ".cortez").exists()


@pytest.mark.parametrize(
    "args",
    [
        ("-h",),
        ("--help",),
        ("help",),
        ("status", "-h"),
        ("status", "--help"),
        ("help", "status"),
        ("create-participant", "--help"),
        ("create-profile", "--help"),
    ],
)
def test_help_works_without_python(binary: Path, args: tuple[str, ...]) -> None:
    result = run(binary, *args)
    assert result.returncode == 0
    assert "Usage:" in result.stdout
    assert (args[0] if args[0].startswith("create-") else "status") in result.stdout
    assert result.stderr == ""
    assert not (binary.parent / ".cortez").exists()


@pytest.mark.parametrize("arg", ["-V", "--version"])
def test_version_works_without_python(binary: Path, arg: str) -> None:
    result = run(binary, arg)
    assert result.returncode == 0
    assert result.stdout == f"cortez {version('cortez')}\n"
    assert result.stderr == ""
    assert not (binary.parent / ".cortez").exists()


def test_redirected_input_does_not_start_the_ui(binary: Path) -> None:
    result = run(binary)
    assert result.returncode == 69
    assert "terminal" in result.stderr


@pytest.mark.parametrize("kind", ["human", "agent"])
def test_introduce_a_participant_later(
    binary: Path, tmp_path: Path, kind: Literal["human", "agent"]
) -> None:
    from cortez import profiles

    created = run(binary, "create-participant", "--kind", kind)
    assert created.returncode == 0, created.stderr
    who = created.stdout.strip()
    database = tmp_path / ".cortez" / "core.sqlite3"
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        assert profiles.get_participant(db, who) == profiles.Participant(who, kind)
        assert profiles.get_profile(db, who) is None

        args = (
            "create-profile",
            "--participant",
            who,
            "--address",
            "El",
            "--pronouns",
            "he/him",
            "--introduction",
            "I like puzzles.",
        )
        added = run(binary, *args)
        assert added.returncode == 0, added.stderr
        assert added.stdout == created.stdout
        duplicate = run(
            binary, "create-profile", "--participant", who, "--name", "Ellis"
        )
        assert duplicate.returncode == 64
        assert "already" in duplicate.stderr and not duplicate.stdout
        assert profiles.get_profile(db, who) == profiles.Profile(
            who, address="El", pronouns="he/him", introduction="I like puzzles."
        )
        assert db.execute("SELECT count(*) FROM participant").fetchone() == (1,)


def test_unknown_participant_cannot_acquire_a_profile(binary: Path) -> None:
    args = ("create-profile", "--participant", "unknown", "--name", "Cleo")
    result = run(binary, *args)
    assert result.returncode != 0
    assert result.stderr and not result.stdout
    assert not (binary.parent / ".cortez").exists()
    assert run(binary, "create-participant", "--kind", "agent").returncode == 0
    missing = run(binary, *args)
    assert missing.returncode == 64
    assert "unknown participant" in missing.stderr.lower() and not missing.stdout


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
def test_new_database_is_private_in_an_existing_directory(
    binary: Path, tmp_path: Path
) -> None:
    directory = tmp_path / ".cortez"
    directory.mkdir()
    original = directory.stat().st_mode
    result = run(binary, "create-participant", "--kind", "agent")
    assert result.returncode == 0, result.stderr
    assert (directory / "core.sqlite3").stat().st_mode & 0o077 == 0
    assert directory.stat().st_mode == original


@pytest.mark.parametrize("name", ["", " ", "\t\u00a0\u2003"])
def test_blank_name_never_initialises(binary: Path, name: str) -> None:
    result = run(binary, "create-profile", "--participant", "unknown", "--name", name)
    assert result.returncode == 64
    assert "--name" in result.stderr
    assert result.stdout == ""
    assert not (binary.parent / ".cortez").exists()


def test_create_preserves_an_unusable_database(binary: Path, tmp_path: Path) -> None:
    directory = tmp_path / ".cortez"
    directory.mkdir()
    database = directory / "core.sqlite3"
    database.write_bytes(b"some other file")
    result = run(binary, "create-participant", "--kind", "agent")
    assert result.returncode == 74
    assert result.stderr and not result.stdout
    assert database.read_bytes() == b"some other file"


def test_create_during_another_write(binary: Path, tmp_path: Path) -> None:
    from cortez.profiles import Profile, create_participant, create_profile, get_profile

    directory = tmp_path / ".cortez"
    directory.mkdir()
    with closing(sqlite3.connect(directory / "core.sqlite3")) as db:
        # Leave the first insert uncommitted until the other writer times out.
        db.execute("BEGIN IMMEDIATE")
        first = create_participant(db, kind="agent")
        cleo = create_profile(db, participant_id=first.id, name="Cleo Verso")
        args = ("create-participant", "--kind", "agent")
        busy = run(binary, *args)
        assert busy.returncode == 75
        assert busy.stderr and not busy.stdout
        db.commit()

        second = run(binary, *args)
        assert second.returncode == 0, second.stderr
        other_id = second.stdout.strip()
        assert other_id and other_id != first.id
        added = run(
            binary, "create-profile", "--participant", other_id, "--name", "Cleo Verso"
        )
        assert added.returncode == 0, added.stderr
        assert get_profile(db, other_id) == Profile(other_id, name="Cleo Verso")
        assert get_profile(db, first.id) == cleo
        assert db.execute("SELECT count(*) FROM profile").fetchone() == (2,)


def test_competing_introductions_cannot_overwrite_each_other(
    binary: Path, tmp_path: Path
) -> None:
    from cortez.profiles import create_profile, get_profile

    created = run(binary, "create-participant", "--kind", "human")
    assert created.returncode == 0, created.stderr
    who = created.stdout.strip()
    with closing(sqlite3.connect(tmp_path / ".cortez" / "core.sqlite3")) as db:
        first = create_profile(db, participant_id=who, name="Ellis")
        args = ("create-profile", "--participant", who, "--address", "El")
        assert run(binary, *args).returncode == 75
        db.commit()
        assert run(binary, *args).returncode == 64
        assert get_profile(db, who) == first


@pytest.mark.skipif(os.name != "posix", reason="uses a POSIX pseudo-terminal")
def test_installed_launcher_opens_and_quits(tmp_path: Path) -> None:
    import termios

    installed = shutil.which("cortez")
    assert installed
    # Like uv tool install, expose a symlink away from the environment.
    launcher = tmp_path / "cortez"
    launcher.symlink_to(Path(installed).absolute())
    master, slave = os.openpty()
    try:
        termios.tcsetwinsize(slave, (24, 80))
        with subprocess.Popen(
            [launcher],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            cwd=tmp_path,
            env={
                **os.environ,
                "HOME": str(tmp_path),
                "PATH": "",
                "TERM": "xterm-256color",
            },
        ) as process:
            try:
                output = bytearray()
                deadline = time.monotonic() + 10
                while process.poll() is None and time.monotonic() < deadline:
                    if select.select([master], [], [], 0.1)[0]:
                        output.extend(os.read(master, 8192))
                        if b"Cortez" in output and b"Quit" in output:
                            os.write(master, b"q")
                            break
                else:
                    pytest.fail(f"no TUI appeared: {output[-500:]!r}")
                assert process.wait(timeout=5) == 0
            finally:
                if process.poll() is None:
                    process.kill()
    finally:
        os.close(master)
        os.close(slave)
    assert not (tmp_path / ".cortez").exists()
