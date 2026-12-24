"""The set of live games on the server, with limits and reaping."""

from __future__ import annotations

import secrets
import threading
import time
from typing import Callable, Mapping

import powerup_chess as chess

from server.game import Game


class RegistryFull(Exception):
    pass


class GameRegistry:
    """Thread-safe map from game id to :class:`Game`.

    At most ``max_games`` games are kept. Only finished games (checkmate,
    stalemate, an automatic draw or a resignation) are reaped, once they
    have been over for ``finished_timeout`` seconds; unfinished games stay
    however long they are idle.
    """

    def __init__(self, max_games: int = 20, finished_timeout: float = 3600,
                 game_factory: Callable[..., Game] = Game) -> None:
        self.max_games = max_games
        self.finished_timeout = finished_timeout
        self.game_factory = game_factory
        self._games: dict[str, Game] = {}
        self._lock = threading.Lock()

    def create(self, white: str, black: str, seats: Mapping[chess.Color, str] | None = None) -> Game:
        """Start a game; ``seats`` maps human colours to the users who own
        them (one user may own both)."""
        self.reap()
        with self._lock:
            if len(self._games) >= self.max_games:
                raise RegistryFull(f"The server is full ({self.max_games} games); try again later")
            game_id = secrets.token_urlsafe(6)
            while game_id in self._games:
                game_id = secrets.token_urlsafe(6)
            game = self.game_factory(white, black, game_id=game_id)
            self._games[game_id] = game
        for color, owner in (seats or {}).items():
            game.claim_seat(color, owner)
        return game

    def get(self, game_id: str) -> Game | None:
        with self._lock:
            return self._games.get(game_id)

    def games(self) -> list[Game]:
        """Live games, newest first."""
        with self._lock:
            games = list(self._games.values())
        return sorted(games, key=lambda g: g.created, reverse=True)

    def summaries(self) -> list[dict]:
        out = []
        for game in self.games():
            with game.lock:
                out.append(game.summary_locked())
        return out

    def reap(self, now: float | None = None) -> list[str]:
        """Remove games that have been over for ``finished_timeout``; returns their ids."""
        now = time.time() if now is None else now
        with self._lock:
            games = list(self._games.items())
        dead = []
        for game_id, game in games:
            with game.lock:
                finished = (game.over_locked() and game.finished_at is not None
                            and now - game.finished_at >= self.finished_timeout)
            if finished:
                dead.append(game_id)
        with self._lock:
            for game_id in dead:
                game = self._games.pop(game_id, None)
                if game is not None:
                    game.close()
        return dead

    def __len__(self) -> int:
        with self._lock:
            return len(self._games)
