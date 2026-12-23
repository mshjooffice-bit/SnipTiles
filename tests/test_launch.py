import os
import subprocess
import sys
import time

import pytest


@pytest.mark.skipif(os.getenv("SNIPTILES_XTEST") != "1", reason="Requires tools/test-display")
def test_app_entry_point_starts_and_stops_cleanly(tmp_path):
    proc = subprocess.Popen(
        [sys.executable, "-m", "sniptiles", "--demo"],
        env={**os.environ, "XDG_CONFIG_HOME": str(tmp_path)},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        for _ in range(100):
            if proc.poll() is not None:
                pytest.fail(proc.communicate()[0])
            result = subprocess.run(
                [
                    "xdotool",
                    "search",
                    "--all",
                    "--onlyvisible",
                    "--pid",
                    str(proc.pid),
                    "--name",
                    "^SnipTiles$",
                ],
                capture_output=True,
            )
            if result.stdout:
                break
            time.sleep(0.05)
        else:
            pytest.fail("Demo window never appeared")
        proc.terminate()
        output = proc.communicate(timeout=6)[0]
        assert proc.returncode == 0, output
        assert "Traceback" not in output and "CRITICAL" not in output
        assert not (tmp_path / "sniptiles/layout.json").exists()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
