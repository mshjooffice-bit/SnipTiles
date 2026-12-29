"""Probe the installed wheel on a native macOS runner without requesting permissions."""

import asyncio
import platform
import sys
from importlib.metadata import version
from importlib.resources import files


def check_graphics():
    import cairo
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_foreign("cairo")
    from gi.events import GLibEventLoopPolicy
    from gi.repository import Gdk, GdkPixbuf, Gtk

    print("GTK", Gtk.get_major_version(), "PyGObject", gi.__version__, GLibEventLoopPolicy)
    icon = files("sniptiles").joinpath("web/mark.svg")
    GdkPixbuf.Pixbuf.new_from_file(str(icon))
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, 32, 16)
    image = Gdk.pixbuf_get_from_surface(surface, 0, 0, 32, 16)
    ok, jpeg = image.save_to_bufferv("jpeg", ["quality"], ["87"])
    if not ok or not jpeg.startswith(b"\xff\xd8"):
        raise RuntimeError("GdkPixbuf JPEG encoding failed")
    print("Cairo", cairo.version, "SVG load and JPEG encoding passed")


def check_frameworks():
    from Quartz import CGEventCreateKeyboardEvent, CGEventPost
    from ScreenCaptureKit import SCContentFilter, SCContentSharingPicker, SCStream

    # Resolve symbols only. Never open the picker, enumerate windows or post events.
    print("ScreenCaptureKit", SCStream, SCContentFilter, SCContentSharingPicker)
    print("Quartz", CGEventCreateKeyboardEvent, CGEventPost)


async def check_transport():
    from aiortc import RTCConfiguration, RTCPeerConnection

    from sniptiles.lan import load_transport

    load_transport()
    peer = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    try:
        peer.createDataChannel("sniptiles")
        offer = await peer.createOffer()
        if "m=application " not in offer.sdp:
            raise RuntimeError("Missing WebRTC data channel")
    finally:
        await peer.close()
    print("Local WebRTC offer created and peer closed")


if __name__ == "__main__":
    print("Python", sys.version, "on", platform.platform(), platform.machine())
    if sys.platform != "darwin" or platform.machine() != sys.argv[1]:
        raise SystemExit("Unexpected macOS runner architecture")
    for name in (
        "sniptiles",
        "aiohttp",
        "aiortc",
        "av",
        "cryptography",
        "pylibsrtp",
        "pyobjc-core",
    ):
        print(name, version(name))
    check_graphics()
    check_frameworks()
    asyncio.run(check_transport())
