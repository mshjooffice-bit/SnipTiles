"""Permission and delivery rules shared by every transport. No network I/O here."""

import time
from typing import Protocol

from .engine import Frame
from .pairing import Gate, Phase
from .stream import Flow


class Board(Protocol):
    def ready(self) -> bool: ...
    def step(self) -> list[Frame]: ...
    def refresh(self) -> None: ...


class Session:
    def __init__(self, engine: Board):
        self.engine = engine
        self.kind = getattr(engine, "kind", "tiles")
        self.gate = Gate(time.monotonic())
        self.flow = Flow()
        self.reason = ""
        self._seen = 0.0
        self.confirmed_before_pause = 0

    def packets(self, now: float) -> list[bytes | str]:
        if self.gate.phase != Phase.LIVE:
            return []
        return self.flow.push(self.engine.step(), now, kind=self.kind)

    def _message(self, data):
        if data == "bye":
            self.stop("Session ended.")
        elif isinstance(data, bytes) and len(data) == 5 and data[4] < len(self.flow.states):
            # A pause can invalidate an image while its receipt is in transit.
            # Ignore obsolete receipts. Only a current one proves liveness.
            if self.flow.ack(data):
                self._seen = time.monotonic()
        elif data == "alive":
            self._seen = time.monotonic()
        else:
            self.stop("Invalid viewer message.")

    def approve(self, code):
        if self.gate.phase != Phase.VERIFY:
            return False
        if not self.engine.ready():
            self.stop("Source changed. Review your tiles.")
            return False
        return self.gate.approve(code, time.monotonic())

    def suspend(self):
        if self.gate.suspend(time.monotonic()):
            self.confirmed_before_pause += self.flow.delivered
            self.engine.refresh()
            self.flow = Flow()

    def stop(self, reason="Sharing stopped."):
        if not self.reason:
            self.reason = reason
        self.gate.stop()
        self.engine.refresh()
        self.flow = Flow()
