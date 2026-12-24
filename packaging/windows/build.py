"""Stage a clean checkout with its private runtime for Inno Setup 6."""

import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import tomllib
import zipfile
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
STAGE = HERE / "stage"
OUT = HERE / "out"
RUNTIME = ROOT / ".windows"


def icon():
    # Render the existing 40-unit SnipTiles mark as a multi-resolution ICO.
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    def pixel(x, y):
        if max(11 - x, x - 29, 0) ** 2 + max(11 - y, y - 29, 0) ** 2 > 121:
            return bytes(4)
        if 8 <= x < 32 and (8 <= y < 16 or (19 <= y < 32 and not 17 <= x < 20)):
            return bytes.fromhex("102621ff")
        return bytes.fromhex("71e6bdff")

    sizes = (16, 24, 32, 48, 64, 128, 256)
    header = struct.pack("<HHH", 0, 1, len(sizes))
    images = b""
    for n in sizes:
        coords = [(i + 0.5) * 40 / n for i in range(n)]
        raw = b"".join(b"\0" + b"".join(pixel(x, y) for x in coords) for y in coords)
        png = (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b"")
        )
        offset = 6 + 16 * len(sizes) + len(images)
        header += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(png), offset)
        images += png
    return header + images


def stage():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version = config["project"]["version"]
    if not re.fullmatch(r"[0-9][0-9a-zA-Z.+-]*", version):
        raise ValueError("Unexpected version")
    STAGE.mkdir()
    target = STAGE / "sniptiles"
    target.mkdir()
    for src in (ROOT / "sniptiles").glob("*.py"):
        shutil.copyfile(src, target / src.name)
    for name in config["tool"]["setuptools"]["package-data"]["sniptiles"]:
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "sniptiles" / name, dest)
    for name in ("LICENSE", "README.md", "SECURITY.md", "constraints.txt"):
        shutil.copyfile(ROOT / name, STAGE / name)
    (STAGE / "SnipTiles.ico").write_bytes(icon())
    shutil.copytree(
        RUNTIME, STAGE / ".windows",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "python.zip", "gtk3.zip", "pip.whl"),
    )
    archive = RUNTIME / "gtk3.zip"
    with zipfile.ZipFile(archive) as gtk:
        for item in gtk.namelist():
            if not item.endswith("/") and re.search(
                r"(^|/)(licenses?/|copying|licen[sc]e|notice|copyright)", item, re.I
            ):
                gtk.extract(item, STAGE / "notices" / "gtk")
    return version


def main():
    if sys.platform != "win32" or any(p.exists() for p in (STAGE, OUT, RUNTIME)):
        sys.exit("Use a fresh Windows checkout without .windows, stage or out directories.")
    compiler = shutil.which("iscc") or str(
        Path(os.environ["ProgramFiles(x86)"]) / "Inno Setup 6" / "ISCC.exe"
    )
    if not Path(compiler).is_file():
        sys.exit("Inno Setup 6 is required on the build machine.")
    # pwsh runners export a PowerShell Core module path. Windows PowerShell
    # must discover its own built-in Get-FileHash when setup.cmd runs.
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    subprocess.run(
        ["cmd.exe", "/d", "/c", "setup.cmd"], cwd=ROOT, check=True,
        stdin=subprocess.DEVNULL, env={**env, "SNIPTILES_KEEP_GTK_ARCHIVE": "1"},
    )
    version = stage()
    subprocess.run(
        [compiler, "SnipTiles.iss"], cwd=HERE, check=True,
        env={**os.environ, "SNIPTILES_VERSION": version},
    )
    exe = OUT / "SnipTiles-Setup.exe"
    with exe.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    (OUT / "SHA256SUMS.txt").write_text(f"{digest}  {exe.name}\n", encoding="ascii")


if __name__ == "__main__":
    main()
