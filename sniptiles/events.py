"""Opt-in local observations. The stock desktop does not load detectors."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from .model import Size


class Detector(Protocol):
    def sample(self, size: Size, bgra: bytes, now: float) -> str | None: ...
    def reset(self) -> None: ...


@dataclass(frozen=True, slots=True)
class Notice:
    slot: int
    kind: str
    when: float


class Monitor:
    """One trusted in-process observer per slot. A faulty observer is retired."""

    def __init__(self, detectors: dict[int, Detector], sink: Callable[[Notice], None]):
        self._detectors = dict(detectors)
        self._sink = sink
        self.disabled: set[int] = set()

    def _retire(self, slot):
        self.disabled.add(slot)
        self._detectors.pop(slot, None)

    def feed(self, slot: int, size: Size, bgra: bytes, now: float):
        detector = self._detectors.get(slot)
        if detector is not None:
            try:
                kind = detector.sample(size, bgra, now)
                if kind:
                    self._sink(Notice(slot, kind, now))
            except Exception:
                self._retire(slot)

    def reset(self, slot: int):
        detector = self._detectors.get(slot)
        if detector is not None:
            try:
                detector.reset()
            except Exception:
                self._retire(slot)
