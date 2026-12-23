"""Synthetic soak receiver. Never log the connection URL or pairing code."""

import asyncio
import json
import struct
import sys
from urllib.parse import urldefrag

import gi

gi.require_version("GdkPixbuf", "2.0")
from aiohttp import ClientSession
from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription
from gi.repository import GdkPixbuf


async def main():
    url, token = urldefrag(input())
    pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    dc = pc.createDataChannel("sniptiles")
    done = asyncio.Event()
    verified = asyncio.Event()
    dc.on("close", done.set)
    chunks = {}
    counts = [0, 0, 0]
    payload_bytes = 0
    failed = False

    @dc.on("message")
    def receive(msg):
        nonlocal failed, payload_bytes
        try:
            if isinstance(msg, str):
                data = json.loads(msg)
                if data["type"] == "authenticate":
                    dc.send("auth:" + token[32:])
                elif data["type"] in ("ended", "grant"):
                    return
                elif data["type"] == "verify":
                    verified.set()
                    print(data["code"], flush=True)
                else:
                    assert data["states"] == ["live"] * 3
                return
            payload_bytes += len(msg)
            seq, i, n, total = struct.unpack("!IBHH", msg[:9])
            buf = chunks.setdefault(seq, [])
            assert len(buf) == n
            buf.append(msg[9:])
            if len(buf) < total:
                return
            png = b"".join(chunks.pop(seq))
            loader = GdkPixbuf.PixbufLoader.new_with_type("png")
            loader.write(png)
            loader.close()
            image = loader.get_pixbuf()
            assert (image.get_width(), image.get_height()) == (350, 50)
            assert len(set(image.get_pixels())) > 2
            counts[i] += 1
            dc.send(msg[:5])
        except Exception:
            failed = True
            done.set()

    try:
        await pc.setLocalDescription(await pc.createOffer())
        async with ClientSession() as client:
            headers = {"Origin": url.rstrip("/"), "Authorization": "Bearer " + token[:32]}
            response = await client.post(
                url + "offer", headers=headers, json={"sdp": pc.localDescription.sdp}
            )
            response.raise_for_status()
            await pc.setRemoteDescription(RTCSessionDescription(**await response.json()))
        while not done.is_set():
            if verified.is_set() and dc.readyState == "open":
                dc.send("alive")
            try:
                await asyncio.wait_for(done.wait(), 2)
            except TimeoutError:
                pass
        print(
            json.dumps(dict(counts=counts, failed=failed, payload_bytes=payload_bytes)), flush=True
        )
    finally:
        await pc.close()
    return int(failed)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
