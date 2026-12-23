"""Tests for the multi-game server: seats, takebacks, registry, auth, HTTP."""

import functools
import http.client
import json
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from urllib.parse import urlencode

import powerup_chess as chess

from server.app import App, allowed_players, make_handler
from server.auth import COOKIE_NAME, Auth
from server.game import Game
from server.registry import GameRegistry, RegistryFull

W, B = chess.WHITE, chess.BLACK
E2, E4, E7, E5 = chess.E2, chess.E4, chess.E7, chess.E5


def wait_for(predicate, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return False


class GameSeatTestCase(unittest.TestCase):
    def test_seats_and_turns(self):
        game = Game()
        tw = game.claim_seat(W, "Alice")
        self.assertIsNotNone(tw)
        self.assertIsNone(game.claim_seat(W, "Mallory"))  # taken
        tb = game.claim_seat(B, "Bob")
        self.assertEqual(game.seats_for(tw), {W})
        self.assertEqual(game.seats_for(tb), {B})
        self.assertEqual(game.seats_for("bogus"), set())
        self.assertEqual(game.seats_for(None), set())
        self.assertEqual(game.player_move(E2, E4, set()), "Not your turn")  # spectator
        self.assertEqual(game.player_move(E7, E5, {B}), "Not your turn")
        self.assertIsNone(game.player_move(E2, E4, {W}))
        self.assertIsNone(game.player_move(E7, E5, {B}))
        self.assertEqual(game.player_move(E2, E4, {W}), "Illegal move")
        state = game.state_for({W})
        self.assertTrue(state["my_turn"])
        self.assertEqual(state["labels"], {"white": "Alice", "black": "Bob"})
        self.assertEqual(state["last_move"], [E7, E5])
        self.assertFalse(game.state_for({B})["my_turn"])
        self.assertEqual(game.state_for({B})["moves"], {})

    def test_one_token_both_seats(self):
        game = Game()
        token = game.claim_seat(W)
        self.assertEqual(game.claim_seat(B, token=token), token)
        self.assertEqual(game.seats_for(token), {W, B})

    def test_bot_seat_cannot_be_claimed(self):
        game = Game("human", "random")
        self.assertIsNone(game.claim_seat(B))
        game.close()

    def test_since_version(self):
        game = Game()
        state = game.state_for(set())
        self.assertEqual(game.state_for(set(), since=state["version"]),
                         {"version": state["version"], "unchanged": True})
        token = game.claim_seat(W)
        self.assertNotIn("unchanged", game.state_for(game.seats_for(token), since=state["version"]))

    def test_takeback_needs_agreement(self):
        game = Game()
        game.claim_seat(W)
        game.claim_seat(B)
        game.player_move(E2, E4, {W})
        self.assertEqual(game.undo({B}), "You have no move to take back")
        self.assertIsNone(game.undo({W}))  # request
        self.assertEqual(game.state_for(set())["takeback_request"], "white")
        self.assertEqual(len(game.board.move_stack), 1)
        self.assertEqual(game.undo(set()), "Only a player can undo")
        self.assertIsNone(game.undo({B}))  # accept
        self.assertEqual(len(game.board.move_stack), 0)
        self.assertIsNone(game.state_for(set())["takeback_request"])

    def test_takeback_request_cleared_by_move(self):
        game = Game()
        game.claim_seat(W)
        game.claim_seat(B)
        game.player_move(E2, E4, {W})
        game.undo({W})
        game.player_move(E7, E5, {B})  # declines by playing on
        self.assertIsNone(game.takeback_request)

    def test_takeback_after_opponent_replied(self):
        game = Game()
        game.claim_seat(W)
        game.claim_seat(B)
        game.player_move(E2, E4, {W})
        game.player_move(E7, E5, {B})
        game.undo({W})
        game.undo({B})
        self.assertEqual(len(game.board.move_stack), 0)  # back to White's turn

    def test_resign(self):
        game = Game()
        game.claim_seat(W)
        self.assertEqual(game.resign(set()), "Only a player can resign")
        self.assertIsNone(game.resign({W}))
        state = game.state_for({W})
        self.assertTrue(state["game_over"])
        self.assertIn("White resigned", state["status"])
        self.assertEqual(game.player_move(E2, E4, {W}), "The game is over")
        self.assertIsNotNone(game.finished_at)

    def test_human_vs_bot_undo(self):
        game = Game("human", "greedy")
        game.claim_seat(W)
        game.player_move(E2, E4, {W})
        self.assertTrue(wait_for(lambda: len(game.board.move_stack) == 2))
        self.assertIsNone(game.undo({W}))
        self.assertEqual(len(game.board.move_stack), 0)
        game.close()

    def test_bot_vs_bot_plays_and_close_stops_it(self):
        game = Game("random", "random", bot_vs_bot_delay=0, chain_delay=0)
        self.assertTrue(wait_for(lambda: len(game.board.move_stack) >= 4))
        game.close()
        time.sleep(0.1)
        plies = len(game.board.move_stack)
        time.sleep(0.2)
        self.assertEqual(len(game.board.move_stack), plies)


class RegistryTestCase(unittest.TestCase):
    def test_create_get_limit(self):
        reg = GameRegistry(max_games=2)
        game, token = reg.create("human", "human", [W], "Alice")
        self.assertIs(reg.get(game.id), game)
        self.assertEqual(game.seats_for(token), {W})
        reg.create("human", "human")
        with self.assertRaises(RegistryFull):
            reg.create("human", "human")
        self.assertEqual(len(reg.summaries()), 2)

    def test_reap_idle_and_finished(self):
        reg = GameRegistry(idle_timeout=100, finished_timeout=10)
        idle, _ = reg.create("human", "human")
        done, token = reg.create("human", "human", [W])
        done.resign(done.seats_for(token))
        now = time.time()
        self.assertEqual(reg.reap(now + 5), [])
        self.assertEqual(reg.reap(now + 20), [done.id])
        self.assertTrue(done.closed)
        self.assertEqual(reg.reap(now + 200), [idle.id])
        self.assertEqual(len(reg), 0)


class AuthTestCase(unittest.TestCase):
    def test_sessions(self):
        auth = Auth("hunter22", session_ttl=60)
        cookie = auth.new_session(now=1000)
        self.assertTrue(auth.valid_session(cookie, now=1030))
        self.assertFalse(auth.valid_session(cookie, now=1061))
        expiry, sig = cookie.split(".")
        self.assertFalse(auth.valid_session(f"{int(expiry) + 999}.{sig}", now=1030))  # tampered
        self.assertFalse(auth.valid_session("", now=1030))
        self.assertFalse(auth.valid_session("garbage", now=1030))
        self.assertFalse(Auth("hunter22").valid_session(cookie, now=1030))  # other key

    def test_password_and_rate_limit(self):
        auth = Auth("hunter22", max_failures_per_ip=3, max_failures_total=5, window=60)
        self.assertTrue(auth.check_password("hunter22", "1.1.1.1", now=0))
        for _ in range(3):
            self.assertFalse(auth.check_password("nope", "1.1.1.1", now=0))
        self.assertTrue(auth.blocked("1.1.1.1", now=1))
        self.assertFalse(auth.blocked("2.2.2.2", now=1))
        self.assertFalse(auth.blocked("1.1.1.1", now=61))  # window passed
        for _ in range(5):
            auth.check_password("nope", "3.3.3.%d" % _, now=100)
        self.assertTrue(auth.blocked("9.9.9.9", now=101))  # global limit


class HTTPTestCase(unittest.TestCase):
    """A live server on a random port, driven by several clients."""

    def setUp(self):
        factory = functools.partial(Game, bot_vs_bot_delay=0.05, chain_delay=0)
        self.registry = GameRegistry(max_games=5, game_factory=factory)
        app = App(self.registry, Auth("correct horse", max_failures_per_ip=3), allowed_players(4))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        for game in self.registry.games():
            game.close()

    def request(self, method, path, body=None, cookie=None, token=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        hdrs = dict(headers or {})
        if cookie:
            hdrs["Cookie"] = f"{COOKIE_NAME}={cookie}"
        if token:
            hdrs["X-Seat-Token"] = token
        data = None
        if body is not None:
            data = urlencode(body)
            hdrs["Content-Type"] = "application/x-www-form-urlencoded"
        conn.request(method, path, data, hdrs)
        res = conn.getresponse()
        raw = res.read()
        conn.close()
        payload = json.loads(raw) if res.getheader("Content-Type", "").startswith("application/json") else raw
        return res, payload

    def login(self):
        res, _ = self.request("POST", "/login", {"password": "correct horse"})
        self.assertEqual(res.status, 303)
        set_cookie = res.getheader("Set-Cookie")
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("Secure", set_cookie)
        self.assertIn("SameSite=Lax", set_cookie)
        return set_cookie.split(";")[0].split("=", 1)[1]

    def test_requires_login(self):
        res, _ = self.request("GET", "/")
        self.assertEqual(res.status, 303)
        self.assertEqual(res.getheader("Location"), "/login")
        res, body = self.request("GET", "/api/games")
        self.assertEqual(res.status, 401)
        res, _ = self.request("POST", "/api/games", {"white": "human", "black": "human"})
        self.assertEqual(res.status, 401)
        res, _ = self.request("GET", "/api/games", cookie="123.forged")
        self.assertEqual(res.status, 401)
        res, page = self.request("GET", "/login")
        self.assertEqual(res.status, 200)
        self.assertIn(b"password", page)

    def test_wrong_password_and_lockout(self):
        for _ in range(3):
            res, _ = self.request("POST", "/login", {"password": "wrong"})
            self.assertEqual(res.status, 401)
        res, _ = self.request("POST", "/login", {"password": "correct horse"})
        self.assertEqual(res.status, 429)  # locked out, even with the right password
        # Behind a local tunnel the client address comes from X-Forwarded-For.
        res, _ = self.request("POST", "/login", {"password": "correct horse"},
                              headers={"X-Forwarded-For": "203.0.113.7"})
        self.assertEqual(res.status, 303)

    def test_two_humans_spectator_and_bot_game(self):
        alice, bob, carol = self.login(), self.login(), self.login()
        res, page = self.request("GET", "/", cookie=alice)
        self.assertEqual(res.status, 200)
        self.assertIn(b"Power-Up Chess", page)

        # Alice creates a human game as White; Bob joins as Black.
        res, created = self.request("POST", "/api/games", {"white": "human", "black": "human",
                                                           "seat": "white", "name": "Alice"}, cookie=alice)
        self.assertEqual(res.status, 200, created)
        gid, ta = created["id"], created["token"]
        res, joined = self.request("POST", f"/api/games/{gid}/join", {"color": "black", "name": "<b>Bob</b>"},
                                   cookie=bob)
        self.assertEqual(res.status, 200, joined)
        tb = joined["token"]
        res, _ = self.request("POST", f"/api/games/{gid}/join", {"color": "black"}, cookie=carol)
        self.assertEqual(res.status, 409)

        # Carol (spectator) cannot move; Bob cannot move White's pieces.
        _, state = self.request("POST", f"/api/games/{gid}/move", {"from": E2, "to": E4}, cookie=carol)
        self.assertEqual(state["status"], "Not your turn")
        _, state = self.request("POST", f"/api/games/{gid}/move", {"from": E2, "to": E4}, cookie=bob, token=tb)
        self.assertEqual(state["status"], "Not your turn")
        _, state = self.request("POST", f"/api/games/{gid}/move", {"from": E2, "to": E4}, cookie=alice, token=ta)
        self.assertEqual(state["status"], "Black to move")
        _, state = self.request("GET", f"/api/games/{gid}/state", cookie=bob, token=tb)
        self.assertTrue(state["my_turn"])
        self.assertEqual(state["my_colors"], ["black"])
        self.assertEqual(state["labels"]["black"], "<b>Bob</b>")  # escaped by the page, not mangled here
        _, again = self.request("GET", f"/api/games/{gid}/state?since={state['version']}", cookie=bob, token=tb)
        self.assertEqual(again, {"version": state["version"], "unchanged": True})

        # Carol starts a bot game to watch; both games run at once.
        res, bot_game = self.request("POST", "/api/games", {"white": "random", "black": "greedy", "seat": "none"},
                                     cookie=carol)
        self.assertEqual(res.status, 200, bot_game)
        self.assertIsNone(bot_game["token"])
        bid = bot_game["id"]
        self.assertTrue(wait_for(lambda: self.request("GET", f"/api/games/{bid}/state", cookie=carol)[1]["squares"]
                                 and len(self.registry.get(bid).board.move_stack) >= 3))
        _, state = self.request("POST", f"/api/games/{bid}/undo", {}, cookie=carol)
        self.assertEqual(state["status"], "Only a player can undo")
        res, bad = self.request("POST", "/api/games", {"white": "random", "black": "human", "seat": "white"},
                                cookie=carol)
        self.assertEqual(res.status, 400)
        res, bad = self.request("POST", "/api/games", {"white": "ab5", "black": "human"}, cookie=carol)
        self.assertEqual(res.status, 400)  # above --max-bot-depth

        _, lobby = self.request("GET", "/api/games", cookie=alice)
        self.assertEqual({g["id"] for g in lobby["games"]}, {gid, bid})
        self.assertNotIn("ab5", lobby["players"])

        # Bob resigns; the game shows as over in the lobby.
        _, state = self.request("POST", f"/api/games/{gid}/resign", {}, cookie=bob, token=tb)
        self.assertTrue(state["game_over"])
        _, lobby = self.request("GET", "/api/games", cookie=alice)
        self.assertTrue(next(g for g in lobby["games"] if g["id"] == gid)["game_over"])

        res, _ = self.request("GET", "/api/games/nosuchgame/state", cookie=alice)
        self.assertEqual(res.status, 404)

    def test_seat_choice_must_match_players(self):
        cookie = self.login()
        for white, black, seat in [("random", "greedy", "white"), ("random", "greedy", "both"),
                                   ("human", "greedy", "black"), ("human", "greedy", "both"),
                                   ("human", "human", "sideways")]:
            res, body = self.request("POST", "/api/games", {"white": white, "black": black, "seat": seat},
                                     cookie=cookie)
            self.assertEqual(res.status, 400, (white, black, seat, body))
        res, created = self.request("POST", "/api/games", {"white": "random", "black": "greedy", "seat": "none"},
                                    cookie=cookie)
        self.assertEqual(res.status, 200)
        self.assertIsNone(created["token"])
        res, created = self.request("POST", "/api/games", {"white": "human", "black": "human", "seat": "both",
                                                           "name": "Hotseat"}, cookie=cookie)
        self.assertEqual(res.status, 200)
        _, state = self.request("GET", f"/api/games/{created['id']}/state", cookie=cookie, token=created["token"])
        self.assertEqual(state["my_colors"], ["white", "black"])
        self.assertEqual(state["open_seats"], [])

    def test_body_limit(self):
        cookie = self.login()
        res, _ = self.request("POST", "/api/games", {"white": "human", "black": "human", "x": "y" * 10000},
                              cookie=cookie)
        self.assertEqual(res.status, 413)


if __name__ == "__main__":
    unittest.main()
