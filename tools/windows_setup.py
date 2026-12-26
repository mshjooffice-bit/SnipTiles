"""Bootstrap a portable, checkout-local GTK runtime for 64-bit Windows."""

import hashlib
import io
import os
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / ".windows"
GTK = RUNTIME / "gtk"
PIP = (
    "https://files.pythonhosted.org/packages/81/58/267b69da183283de67d6f1567dca30b7725f556a5a96451a096e426097e4/pip-26.3.1-py3-none-any.whl",
    "5a08f47025d7d2502ca1434017098ba9ad26ab253cbfde8065aa4accc0d22afb",
)
GVSBUILD = (
    "https://github.com/wingtk/gvsbuild/releases/download/2026.12.0/GTK3_Gvsbuild_2026.12.0_x64.zip",
    "1539a6210b9b07790087c8075683d4d8d6911cfdee062663e8602e5e2d8f8e36",
)


def verified(path, digest):
    if not path.is_file():
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == digest


def download(path, url, digest):
    if not verified(path, digest):
        print(f"Downloading {path.name} ...", flush=True)
        with urllib.request.urlopen(url, timeout=120) as response, path.open("wb") as dest:
            while chunk := response.read(1024 * 1024):
                dest.write(chunk)
        if not verified(path, digest):
            raise ValueError(f"Integrity check failed for {path.name}. Run setup again.")


def runtime_file(name):
    # Leave out debug symbols, SDKs, GTK 4, developer tools and large icon trees.
    if name.startswith("bin/") and name.endswith(".dll"):
        return not any(
            key in name for key in ("mm-", "gtk-4", "gtksource", "libssl-", "libcrypto-", "sigc-")
        )
    return (
        name.startswith(("lib/girepository-1.0/", "lib/gdk-pixbuf-2.0/", "etc/fonts/"))
        or name
        in (
            "share/glib-2.0/schemas/gschemas.compiled",
            "share/icons/Adwaita/index.theme",
            "share/icons/hicolor/index.theme",
        )
        or (
            name.startswith("share/icons/Adwaita/")
            and name.endswith(
                (
                    "/edit-find-symbolic.svg",
                    "/edit-clear-symbolic.svg",
                    "/pan-down-symbolic.svg",
                    "/window-close-symbolic.svg",
                    "/image-missing-symbolic.svg",
                )
            )
        )
    )


def install_gtk(archive):
    print("Extracting GTK 3 runtime files ...", flush=True)
    with zipfile.ZipFile(archive) as src:
        for name in src.namelist():
            if runtime_file(name):
                src.extract(name, GTK)
            elif name.startswith("wheels/") and name.endswith(".whl"):
                with zipfile.ZipFile(io.BytesIO(src.read(name))) as wheel:
                    wheel.extractall(RUNTIME / "Lib/site-packages")


def main():
    if Path(sys.executable).resolve() != RUNTIME / "python.exe":
        sys.exit("Run setup.cmd to use the project-local Python runtime.")
    archive = RUNTIME / "gtk3.zip"
    download(RUNTIME / "pip.whl", *PIP)
    download(archive, *GVSBUILD)
    install_gtk(archive)
    (RUNTIME / "python315._pth").write_text(
        "python315.zip\n.\nLib\\site-packages\n..\npip.whl\nimport site\n", encoding="ascii"
    )
    (RUNTIME / "sitecustomize.py").write_bytes((ROOT / "tools/windows_paths.py").read_bytes())
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "--isolated",
            "--disable-pip-version-check",
            "install",
            "--no-cache-dir",
            "--only-binary=:all:",
            "--no-warn-script-location",
            "-c",
            str(ROOT / "constraints.txt"),
            "aiohttp",
            "aiortc",
            "qrcode",
            "ifaddr",
        ],
        check=True,
    )
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import gi, cairo, aiortc, aiohttp, qrcode, ifaddr; "
            "gi.require_version('Gtk', '3.0'); from gi.repository import Gtk; "
            "print('GTK', Gtk.get_major_version(), 'loaded.')",
        ],
        check=True,
    )
    if os.environ.get("SNIPTILES_KEEP_GTK_ARCHIVE") != "1":
        archive.unlink()
    print("Setup complete. Start SnipTiles with run.cmd.")


if __name__ == "__main__":
    main()
