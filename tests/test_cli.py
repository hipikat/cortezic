"""Exercise the installed executable with a disposable home."""

import os
import select
import shutil
import subprocess
import time
from importlib.metadata import version
from pathlib import Path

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
    [("stats",), ("status", "extra"), ("--unknown",), ("status", "--unknown")],
)
def test_invalid_arguments_never_open_the_ui(
    binary: Path, args: tuple[str, ...]
) -> None:
    result = run(binary, *args)
    assert result.returncode == 64
    assert "Usage:" in result.stderr
    assert result.stdout == ""
    assert not (binary.parent / ".cortez").exists()


@pytest.mark.parametrize(
    "args",
    [
        ("-h",),
        ("--help",),
        ("help",),
        ("status", "-h"),
        ("status", "--help"),
        ("help", "status"),
    ],
)
def test_help_works_without_python(binary: Path, args: tuple[str, ...]) -> None:
    result = run(binary, *args)
    assert result.returncode == 0
    assert "Usage:" in result.stdout
    assert "status" in result.stdout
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
