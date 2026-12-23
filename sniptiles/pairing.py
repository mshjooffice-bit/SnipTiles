"""A one-use invitation is separate from permission to receive pixels."""

import secrets
from enum import StrEnum


class Phase(StrEnum):
    WAITING = "waiting"
    CONNECTING = "connecting"
    VERIFY = "verify"
    LIVE = "live"
    PAUSED = "paused"
    CLOSED = "closed"


class Gate:
    def __init__(self, now: float):
        self.secret = secrets.token_urlsafe(24)
        # Only the admission half is sent in the request header. The second
        # half must be presented inside the encrypted data channel.
        self.proof = secrets.token_urlsafe(24)
        self.ticket = self.resume_proof = self.revoke = ""
        self.phase = Phase.WAITING
        self.deadline = now + 120
        self._code = ""
        self.attempts = 0

    def expired(self, now: float):
        if self.phase not in (Phase.CLOSED, Phase.LIVE) and now >= self.deadline:
            self.stop()
        return self.phase == Phase.CLOSED

    def claim(self, secret: str, now: float) -> bool:
        if (
            self.expired(now)
            or self.phase != Phase.WAITING
            or not secret.isascii()
            or not secrets.compare_digest(secret, self.secret)
        ):
            return False
        self.secret = ""
        self.phase = Phase.CONNECTING
        self.deadline = now + 18
        return True

    def challenge(self, now: float) -> str:
        if self.expired(now) or self.phase != Phase.CONNECTING:
            raise ValueError("Invitation is no longer available.")
        self.proof = ""
        self.phase = Phase.VERIFY
        self.deadline = now + 60
        self._code = f"{secrets.randbelow(1_000_000):06d}"
        return self._code

    def approve(self, code: str, now: float) -> bool:
        if self.expired(now) or self.phase != Phase.VERIFY:
            return False
        if code.isascii() and secrets.compare_digest(self._code, code):
            self.issue_grant()
            self._code = ""
            return True
        self.attempts += 1
        if self.attempts >= 3:
            self.stop()
        return False

    def issue_grant(self):
        self.ticket = secrets.token_urlsafe(24)
        self.resume_proof = secrets.token_urlsafe(24)
        self.revoke = secrets.token_urlsafe(24)
        self.phase = Phase.LIVE

    def suspend(self, now: float) -> bool:
        if self.phase != Phase.LIVE:
            return False
        self.phase = Phase.PAUSED
        self.deadline = now + 120
        return True

    @staticmethod
    def matches(value: str, expected: str) -> bool:
        return bool(expected) and value.isascii() and secrets.compare_digest(value, expected)

    def can_resume(self, ticket: str, now: float) -> bool:
        return (
            not self.expired(now)
            and self.phase == Phase.PAUSED
            and self.matches(ticket, self.ticket)
        )

    def resume(self, proof: str, now: float) -> bool:
        if (
            self.expired(now)
            or self.phase != Phase.PAUSED
            or not self.matches(proof, self.resume_proof)
        ):
            return False
        self.phase = Phase.LIVE
        return True

    def stop(self):
        self.ticket = self.resume_proof = self.revoke = self.proof = ""
        self.phase = Phase.CLOSED
        self.secret = self._code = ""
