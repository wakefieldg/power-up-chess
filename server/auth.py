"""Shared-password login: signed session cookies and failed-login limits.

Only a salted PBKDF2 hash of the password is kept in memory. Sessions are
``<expiry>.<hmac>`` cookies signed with a key generated at start-up, so
restarting the server logs everyone out (fine for a server run by hand).
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import threading
import time
from collections import deque

COOKIE_NAME = "pup_session"


class Auth:
    def __init__(self, password: str, session_ttl: float = 7 * 24 * 3600,
                 max_failures_per_ip: int = 5, max_failures_total: int = 30, window: float = 15 * 60) -> None:
        if not password:
            raise ValueError("empty password")
        self._salt = os.urandom(16)
        self._hash = self._derive(password)
        self._key = secrets.token_bytes(32)
        self.session_ttl = session_ttl
        self.max_failures_per_ip = max_failures_per_ip
        self.max_failures_total = max_failures_total
        self.window = window
        self._failures: dict[str, deque[float]] = {}
        self._all_failures: deque[float] = deque()
        self._lock = threading.Lock()

    def _derive(self, password: str) -> bytes:
        return hashlib.pbkdf2_hmac("sha256", password.encode(), self._salt, 200_000)

    # --- sessions -----------------------------------------------------------

    def _sign(self, payload: str) -> str:
        return hmac.new(self._key, payload.encode(), hashlib.sha256).hexdigest()

    def new_session(self, now: float | None = None) -> str:
        expiry = str(int((time.time() if now is None else now) + self.session_ttl))
        return f"{expiry}.{self._sign(expiry)}"

    def valid_session(self, value: str | None, now: float | None = None) -> bool:
        if not value or "." not in value:
            return False
        expiry, sig = value.split(".", 1)
        if not hmac.compare_digest(sig, self._sign(expiry)):
            return False
        try:
            return int(expiry) > (time.time() if now is None else now)
        except ValueError:
            return False

    # --- login --------------------------------------------------------------

    def _prune(self, now: float) -> None:
        cutoff = now - self.window
        while self._all_failures and self._all_failures[0] < cutoff:
            self._all_failures.popleft()
        for ip in list(self._failures):
            q = self._failures[ip]
            while q and q[0] < cutoff:
                q.popleft()
            if not q:
                del self._failures[ip]

    def blocked(self, ip: str, now: float | None = None) -> bool:
        """Too many recent failed logins from ``ip`` (or from everyone: behind
        a tunnel the client address may not be known)."""
        now = time.time() if now is None else now
        with self._lock:
            self._prune(now)
            return (len(self._failures.get(ip, ())) >= self.max_failures_per_ip
                    or len(self._all_failures) >= self.max_failures_total)

    def check_password(self, password: str, ip: str, now: float | None = None) -> bool:
        """True if ``password`` is right. Callers check :meth:`blocked` first;
        a wrong password counts as a failure for ``ip``."""
        now = time.time() if now is None else now
        ok = hmac.compare_digest(self._derive(password or ""), self._hash)
        if not ok:
            with self._lock:
                self._failures.setdefault(ip, deque()).append(now)
                self._all_failures.append(now)
        return ok
