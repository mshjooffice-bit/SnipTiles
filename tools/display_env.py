import os
import subprocess
import sys
import tempfile

with tempfile.TemporaryDirectory(prefix="sniptiles-desktop-") as tmp:
    for name in ("CONFIG", "CACHE", "DATA"):
        os.environ[f"XDG_{name}_HOME"] = os.path.join(tmp, name)
    sys.exit(subprocess.call(["tools/test-display", "--inside", *sys.argv[1:]]))
