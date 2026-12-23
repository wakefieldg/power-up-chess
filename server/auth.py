"""Login for a fixed set of named users sharing one password.

Only a salted PBKDF2 hash of the password is kept in memory. Sessions are
``<user>.<expiry>.<hmac>`` cookies signed with a key generated at start-up,
so restarting the server logs everyone out (fine for a server run by hand).
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from collections import deque

COOKIE_NAME = "pup_session"
USER_NAME = re.compile(r"^[A-Za-z0-9_-]{1,24}$")


class Auth:
    def __init__(self, password: str, users: list[str], session_ttl: float = 7 * 24 * 3600,
                 max_failures_per_ip: int = 5, max_failures_total: int = 30, window: float = 15 * 60) -> None:
        if not password:
            raise ValueError("empty password")
        if not users:
            raise ValueError("no users")
        for user in users:
            if not USER_NAME.match(user):
                raise ValueError(f"user names are letters, digits, _ or - (at most 24): {user!r}")
        if len({u.lower() for u in users}) != len(users):
            raise ValueError("user names must differ (ignoring case)")
        self.users = list(users)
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

    def canonical_user(self, name: str | None) -> str | None:
        """The configured spelling of ``name`` (case ignored), or None."""
        name = (name or "").strip().lower()
        return next((user for user in self.users if user.lower() == name), None)

    # --- sessions -----------------------------------------------------------

    def _sign(self, payload: str) -> str:
        return hmac.new(self._key, payload.encode(), hashlib.sha256).hexdigest()

    def new_session(self, user: str, now: float | None = None) -> str:
        if user not in self.users:
            raise ValueError(f"unknown user {user!r}")
        expiry = str(int((time.time() if now is None else now) + self.session_ttl))
        payload = f"{user}.{expiry}"
        return f"{payload}.{self._sign(payload)}"

    def session_user(self, value: str | None, now: float | None = None) -> str | None:
        """The user a session cookie belongs to, or None if it is not valid."""
        parts = (value or "").split(".")
        if len(parts) != 3:
            return None
        user, expiry, sig = parts
        if not hmac.compare_digest(sig, self._sign(f"{user}.{expiry}")):
            return None
        try:
            if int(expiry) <= (time.time() if now is None else now):
                return None
        except ValueError:
            return None
        return user if user in self.users else None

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

    def check_login(self, name: str, password: str, ip: str, now: float | None = None) -> str | None:
        """The logged-in user if ``name`` is a user and ``password`` is right,
        else None. Callers check :meth:`blocked` first; a failure counts
        against ``ip``."""
        now = time.time() if now is None else now
        user = self.canonical_user(name)
        ok = hmac.compare_digest(self._derive(password or ""), self._hash)  # always hash: same timing
        if user is not None and ok:
            return user
        with self._lock:
            self._failures.setdefault(ip, deque()).append(now)
            self._all_failures.append(now)
        return None
