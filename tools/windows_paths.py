"""Process-local GTK search paths for the bundled Windows interpreter."""

import os
from pathlib import Path

gtk = Path(__file__).resolve().parent / "gtk"
dlls = os.add_dll_directory(str(gtk / "bin"))
os.environ["PATH"] = str(gtk / "bin") + os.pathsep + os.environ.get("PATH", "")
os.environ["GI_TYPELIB_PATH"] = str(gtk / "lib/girepository-1.0")
os.environ["GSETTINGS_SCHEMA_DIR"] = str(gtk / "share/glib-2.0/schemas")
os.environ["GSETTINGS_BACKEND"] = "memory"
os.environ["XDG_DATA_DIRS"] = str(gtk / "share")
os.environ["GDK_PIXBUF_MODULE_FILE"] = str(gtk / "lib/gdk-pixbuf-2.0/2.10.0/loaders.cache")
