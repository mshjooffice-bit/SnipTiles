"""Transport-neutral, bounded latest-frame delivery for one subscriber."""

import json
import struct

from .engine import Frame, WindowState

CHUNK = 12 * 1024
HEADER = struct.Struct("!IBHH")


class Flow:
    def __init__(self):
        self._seq = 0
        self._outstanding: dict[int, tuple[bytes, float]] = {}
        self._latest: dict[int, bytes] = {}
        self._last = -10.0
        self._states = ()
        self.delivered = 0
        self.coalesced = 0

    @property
    def states(self):
        return self._states

    @property
    def waiting(self):
        return bool(self._outstanding)

    def heartbeat(self, now, kind, *, changed=False):
        if not changed and now - self._last < 1:
            return []
        self._last = now
        return [json.dumps(dict(type="board", states=self._states, kind=kind))]

    def push(self, frames: list[Frame], now: float, *, kind="tiles") -> list[bytes | str]:
        states = tuple(f.status for f in frames)
        changed = states != self._states
        self._states = states
        packets: list[bytes | str] = self.heartbeat(now, kind, changed=changed)
        for i, f in enumerate(frames):
            if f.status != WindowState.LIVE:
                self._outstanding.pop(i, None)
                self._latest.pop(i, None)
                continue
            if f.image:
                if i in self._latest:
                    self.coalesced += 1
                self._latest[i] = f.image
            if i not in self._latest or i in self._outstanding:
                continue
            image = self._latest.pop(i)
            self._seq = (self._seq + 1) % 2**32
            self._outstanding[i] = (struct.pack("!IB", self._seq, i), now)
            count = (len(image) + CHUNK - 1) // CHUNK
            for part in range(count):
                header = HEADER.pack(self._seq, i, part, count)
                packets.append(header + image[part * CHUNK : (part + 1) * CHUNK])
        return packets

    def ack(self, token: bytes) -> bool:
        if len(token) != 5:
            return False
        i = token[4]
        if i not in self._outstanding or self._outstanding[i][0] != token:
            return False
        del self._outstanding[i]
        self.delivered += 1
        return True

    def stalled(self, now: float) -> bool:
        return any(now - at > 6 for _, at in self._outstanding.values())
