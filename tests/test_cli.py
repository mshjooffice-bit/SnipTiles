import os
import subprocess
import sys


def command(*args):
    return subprocess.run(
        [sys.executable, "-m", "sniptiles", *args],
        env={**os.environ, "DISPLAY": ""},
        text=True,
        capture_output=True,
    )


def test_doctor_on_missing_display_explains_requirement():
    result = command("--doctor")
    if sys.platform == "win32":
        assert "Windows desktop" in result.stdout and "Traceback" not in result.stderr
        return
    if sys.platform == "darwin":
        assert "macOS" in result.stdout and "Traceback" not in result.stderr
        return
    assert result.returncode != 0
    assert "X11" in result.stdout and "Traceback" not in result.stderr


def test_unpaired_credentials_rejected_before_start():
    result = command("--cert", "missing.pem")
    assert result.returncode == 2 and "--key" in result.stderr


def test_version_without_display():
    assert command("--version").stdout.strip().startswith("SnipTiles ")
