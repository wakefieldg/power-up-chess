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

from server.app import App, allowed_bots, make_handler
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
        self.assertTrue(game.claim_seat(W, "Gideon"))
        self.assertFalse(game.claim_seat(W, "Olly"))  # taken
        self.assertTrue(game.claim_seat(B, "Olly"))
        self.assertEqual(game.seats_for("Gideon"), {W})
        self.assertEqual(game.seats_for("Olly"), {B})
        self.assertEqual(game.seats_for("Mallory"), set())
        self.assertEqual(game.seats_for(None), set())
        self.assertEqual(game.player_move(E2, E4, set()), "Not your turn")  # spectator
        self.assertEqual(game.player_move(E7, E5, {B}), "Not your turn")
        self.assertIsNone(game.player_move(E2, E4, {W}))
        self.assertIsNone(game.player_move(E7, E5, {B}))
        self.assertEqual(game.player_move(E2, E4, {W}), "Illegal move")
        state = game.state_for({W})
        self.assertTrue(state["my_turn"])
        self.assertEqual(state["labels"], {"white": "Gideon", "black": "Olly"})
        self.assertEqual(state["last_move"], [E7, E5])
        self.assertFalse(game.state_for({B})["my_turn"])
        self.assertEqual(game.state_for({B})["moves"], {})

    def test_one_user_both_seats(self):
        game = Game()
        game.claim_seat(W, "Gideon")
        self.assertTrue(game.claim_seat(B, "Gideon"))
        self.assertEqual(game.seats_for("Gideon"), {W, B})

    def test_bot_seat_cannot_be_claimed(self):
        game = Game("human", "random")
        self.assertFalse(game.claim_seat(B, "Olly"))
        game.close()

    def test_since_version(self):
        game = Game()
        state = game.state_for(set())
        self.assertEqual(game.state_for(set(), since=state["version"]),
                         {"version": state["version"], "unchanged": True})
        game.claim_seat(W, "Gideon")
        self.assertNotIn("unchanged", game.state_for({W}, since=state["version"]))

    def test_takeback_needs_agreement(self):
        game = Game()
        game.claim_seat(W, "Gideon")
        game.claim_seat(B, "Olly")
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
        game.claim_seat(W, "Gideon")
        game.claim_seat(B, "Olly")
        game.player_move(E2, E4, {W})
        game.undo({W})
        game.player_move(E7, E5, {B})  # declines by playing on
        self.assertIsNone(game.takeback_request)

    def test_takeback_after_opponent_replied(self):
        game = Game()
        game.claim_seat(W, "Gideon")
        game.claim_seat(B, "Olly")
        game.player_move(E2, E4, {W})
        game.player_move(E7, E5, {B})
        game.undo({W})
        game.undo({B})
        self.assertEqual(len(game.board.move_stack), 0)  # back to White's turn

    def test_resign(self):
        game = Game()
        game.claim_seat(W, "Gideon")
        self.assertEqual(game.resign(set()), "Only a player can resign")
        self.assertIsNone(game.resign({W}))
        state = game.state_for({W})
        self.assertTrue(state["game_over"])
        self.assertIn("White resigned", state["status"])
        self.assertEqual(game.player_move(E2, E4, {W}), "The game is over")
        self.assertIsNotNone(game.finished_at)

    def test_human_vs_bot_undo(self):
        game = Game("human", "greedy")
        game.claim_seat(W, "Gideon")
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
        game = reg.create("human", "human", {W: "Gideon", B: "Olly"})
        self.assertIs(reg.get(game.id), game)
        self.assertEqual(game.seats_for("Gideon"), {W})
        self.assertEqual(game.seats_for("Olly"), {B})
        reg.create("human", "human")
        with self.assertRaises(RegistryFull):
            reg.create("human", "human")
        self.assertEqual(len(reg.summaries()), 2)

    def test_reap_only_finished(self):
        reg = GameRegistry(finished_timeout=10)
        idle = reg.create("human", "human")
        done = reg.create("human", "human", {W: "Gideon"})
        done.resign({W})
        now = time.time()
        self.assertEqual(reg.reap(now + 5), [])
        self.assertEqual(reg.reap(now + 20), [done.id])
        self.assertTrue(done.closed)
        self.assertEqual(reg.reap(now + 10 ** 7), [])  # unfinished: kept however idle
        self.assertIs(reg.get(idle.id), idle)
        self.assertFalse(idle.closed)

    def test_reap_checkmate_and_stalemate(self):
        reg = GameRegistry(finished_timeout=10)
        mate = reg.create("human", "human", {W: "Gideon", B: "Olly"})
        stale = reg.create("human", "human", {W: "Gideon", B: "Olly"})
        for game, fen in ((mate, "7k/6Q1/6K1/8/8/8/8/8 b - - 0 1 bu=wb"),
                          (stale, "7k/6R1/5K2/8/8/8/8/8 b - - 0 1 bu=wb")):
            with game.lock:
                game.board.set_fen(fen)
                game._changed_locked()
        self.assertTrue(mate.board.is_checkmate())
        self.assertTrue(stale.board.is_stalemate())
        self.assertEqual(reg.reap(time.time() + 5), [])
        self.assertEqual(sorted(reg.reap(time.time() + 20)), sorted([mate.id, stale.id]))

    def test_undone_finished_game_is_kept(self):
        reg = GameRegistry(finished_timeout=10)
        game = reg.create("human", "random")
        game.close()  # no bot thread: drive the board directly
        with game.lock:
            game.board.set_fen("7k/8/5QK1/8/8/8/8/8 w - - 0 1 bu=wb")
            game.board.push(chess.Move.from_uci("f6g7"))  # mate
            game._changed_locked()
        self.assertIsNotNone(game.finished_at)
        game.undo({W})
        self.assertIsNone(game.finished_at)
        self.assertEqual(reg.reap(time.time() + 10 ** 7), [])


class AuthTestCase(unittest.TestCase):
    USERS = ["Gideon", "Olly"]

    def test_sessions(self):
        auth = Auth("hunter22", self.USERS, session_ttl=60)
        cookie = auth.new_session("Olly", now=1000)
        self.assertEqual(auth.session_user(cookie, now=1030), "Olly")
        self.assertIsNone(auth.session_user(cookie, now=1061))
        user, expiry, sig = cookie.split(".")
        self.assertIsNone(auth.session_user(f"Gideon.{expiry}.{sig}", now=1030))  # other user, same signature
        self.assertIsNone(auth.session_user(f"{user}.{int(expiry) + 999}.{sig}", now=1030))  # tampered
        self.assertIsNone(auth.session_user("", now=1030))
        self.assertIsNone(auth.session_user("garbage", now=1030))
        self.assertIsNone(Auth("hunter22", self.USERS).session_user(cookie, now=1030))  # other key
        self.assertIsNone(Auth("hunter22", ["Gideon"], session_ttl=60).session_user(cookie, now=1030))

    def test_user_names(self):
        with self.assertRaises(ValueError):
            Auth("hunter22", ["Gid.eon"])  # a dot would break the cookie format
        with self.assertRaises(ValueError):
            Auth("hunter22", ["Olly", "olly"])
        with self.assertRaises(ValueError):
            Auth("hunter22", [])

    def test_login_and_rate_limit(self):
        auth = Auth("hunter22", self.USERS, max_failures_per_ip=3, max_failures_total=5, window=60)
        self.assertEqual(auth.check_login("gideon", "hunter22", "1.1.1.1", now=0), "Gideon")
        self.assertIsNone(auth.check_login("Mallory", "hunter22", "1.1.1.1", now=0))  # not a user
        for _ in range(2):
            self.assertIsNone(auth.check_login("Olly", "nope", "1.1.1.1", now=0))
        self.assertTrue(auth.blocked("1.1.1.1", now=1))
        self.assertFalse(auth.blocked("2.2.2.2", now=1))
        self.assertFalse(auth.blocked("1.1.1.1", now=61))  # window passed
        for i in range(5):
            auth.check_login("Olly", "nope", "3.3.3.%d" % i, now=100)
        self.assertTrue(auth.blocked("9.9.9.9", now=101))  # global limit


class HTTPTestCase(unittest.TestCase):
    """A live server on a random port, driven by several browser sessions."""

    def setUp(self):
        factory = functools.partial(Game, bot_vs_bot_delay=0.05, chain_delay=0)
        self.registry = GameRegistry(max_games=5, game_factory=factory)
        auth = Auth("correct horse", ["Gideon", "Olly"], max_failures_per_ip=3)
        app = App(self.registry, auth, allowed_bots(4))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        for game in self.registry.games():
            game.close()

    def request(self, method, path, body=None, cookie=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        hdrs = dict(headers or {})
        if cookie:
            hdrs["Cookie"] = f"{COOKIE_NAME}={cookie}"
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

    def login(self, user):
        res, _ = self.request("POST", "/login", {"user": user, "password": "correct horse"})
        self.assertEqual(res.status, 303)
        set_cookie = res.getheader("Set-Cookie")
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("Secure", set_cookie)
        self.assertIn("SameSite=Lax", set_cookie)
        return set_cookie.split(";")[0].split("=", 1)[1]

    def move(self, gid, cookie, frm, to):
        return self.request("POST", f"/api/games/{gid}/move", {"from": frm, "to": to}, cookie=cookie)[1]

    def test_requires_login(self):
        res, _ = self.request("GET", "/")
        self.assertEqual(res.status, 303)
        self.assertEqual(res.getheader("Location"), "/login")
        res, body = self.request("GET", "/api/games")
        self.assertEqual(res.status, 401)
        res, _ = self.request("POST", "/api/games", {"white": "Gideon", "black": "Olly"})
        self.assertEqual(res.status, 401)
        res, _ = self.request("GET", "/api/games", cookie="Gideon.99999999999.forged")
        self.assertEqual(res.status, 401)
        res, page = self.request("GET", "/login")
        self.assertEqual(res.status, 200)
        self.assertIn(b'<option value="Gideon">Gideon</option><option value="Olly">Olly</option>', page)

    def test_wrong_password_unknown_user_and_lockout(self):
        res, _ = self.request("POST", "/login", {"user": "Mallory", "password": "correct horse"})
        self.assertEqual(res.status, 401)
        for _ in range(2):
            res, _ = self.request("POST", "/login", {"user": "Olly", "password": "wrong"})
            self.assertEqual(res.status, 401)
        res, _ = self.request("POST", "/login", {"user": "Olly", "password": "correct horse"})
        self.assertEqual(res.status, 429)  # locked out, even with the right password
        # Behind a local tunnel the client address comes from X-Forwarded-For.
        res, _ = self.request("POST", "/login", {"user": "Olly", "password": "correct horse"},
                              headers={"X-Forwarded-For": "203.0.113.7"})
        self.assertEqual(res.status, 303)

    def test_gideon_vs_olly_from_separate_sessions(self):
        gideon, olly = self.login("Gideon"), self.login("Olly")
        gideon_phone = self.login("Gideon")  # the same user in a second browser
        res, page = self.request("GET", "/", cookie=olly)
        self.assertEqual(res.status, 200)
        self.assertIn(b'const ME = "Olly";', page)
        self.assertIn(b"Rules: how power-up chess differs", page)
        self.assertNotIn(b"__RULES__", page)

        res, created = self.request("POST", "/api/games", {"white": "Gideon", "black": "Olly"}, cookie=gideon)
        self.assertEqual(res.status, 200, created)
        gid = created["id"]

        # Olly sees the game in the lobby with his seat, and cannot move White.
        _, lobby = self.request("GET", "/api/games", cookie=olly)
        self.assertEqual(lobby["me"], "Olly")
        self.assertEqual(lobby["users"], ["Gideon", "Olly"])
        game = next(g for g in lobby["games"] if g["id"] == gid)
        self.assertEqual(game["seats"], {"white": "Gideon", "black": "Olly"})
        self.assertEqual(game["labels"], {"white": "Gideon", "black": "Olly"})
        self.assertEqual(self.move(gid, olly, E2, E4)["status"], "Not your turn")
        _, state = self.request("GET", f"/api/games/{gid}/state", cookie=gideon)
        self.assertFalse(state["can_undo"])  # nothing to take back yet

        # Gideon moves from his second browser; Olly replies.
        state = self.move(gid, gideon_phone, E2, E4)
        self.assertEqual(state["status"], "Black to move")
        _, state = self.request("GET", f"/api/games/{gid}/state", cookie=olly)
        self.assertTrue(state["my_turn"])
        self.assertEqual(state["my_colors"], ["black"])
        _, again = self.request("GET", f"/api/games/{gid}/state?since={state['version']}", cookie=olly)
        self.assertEqual(again, {"version": state["version"], "unchanged": True})
        _, state = self.request("GET", f"/api/games/{gid}/state", cookie=olly)
        self.assertFalse(state["can_undo"])  # Olly has not moved yet
        self.assertIsNone(self.move(gid, olly, E7, E5).get("error"))
        _, state = self.request("GET", f"/api/games/{gid}/state", cookie=gideon)
        self.assertTrue(state["my_turn"])
        self.assertEqual(state["last_move"], [E7, E5])

        # Takeback: Gideon asks, Olly accepts.
        _, state = self.request("POST", f"/api/games/{gid}/undo", {}, cookie=gideon)
        self.assertEqual(state["takeback_request"], "white")
        _, state = self.request("GET", f"/api/games/{gid}/state", cookie=olly)
        self.assertIn("White: Gideon, Black: Olly", state["transcript"])
        _, state = self.request("POST", f"/api/games/{gid}/undo", {}, cookie=olly)
        self.assertEqual(state["squares"], self.registry.get(gid).state_for(set())["squares"])
        self.assertEqual(len(self.registry.get(gid).board.move_stack), 0)

        # Olly resigns; the lobby shows it as over.
        _, state = self.request("POST", f"/api/games/{gid}/resign", {}, cookie=olly)
        self.assertTrue(state["game_over"])
        self.assertIn("Black resigned", state["status"])

    def test_other_modes(self):
        gideon, olly = self.login("Gideon"), self.login("Olly")
        # Human vs bot: Olly against a bot; Gideon can only watch it.
        _, vs_bot = self.request("POST", "/api/games", {"white": "Olly", "black": "greedy"}, cookie=olly)
        self.assertEqual(self.move(vs_bot["id"], gideon, E2, E4)["status"], "Not your turn")
        self.move(vs_bot["id"], olly, E2, E4)
        game = self.registry.get(vs_bot["id"])
        self.assertTrue(wait_for(lambda: len(game.board.move_stack) == 2))
        # Bot vs bot: anyone watches, nobody can undo.
        _, bots = self.request("POST", "/api/games", {"white": "random", "black": "greedy"}, cookie=gideon)
        game = self.registry.get(bots["id"])
        self.assertTrue(wait_for(lambda: len(game.board.move_stack) >= 3))
        _, state = self.request("POST", f"/api/games/{bots['id']}/undo", {}, cookie=gideon)
        self.assertEqual(state["status"], "Only a player can undo")
        # Both sides yourself: free undo.
        _, solo = self.request("POST", "/api/games", {"white": "gideon", "black": "Gideon"}, cookie=gideon)
        self.move(solo["id"], gideon, E2, E4)
        self.move(solo["id"], gideon, E7, E5)
        _, state = self.request("GET", f"/api/games/{solo['id']}/state", cookie=gideon)
        self.assertEqual(state["my_colors"], ["white", "black"])
        self.request("POST", f"/api/games/{solo['id']}/undo", {}, cookie=gideon)
        self.assertEqual(len(self.registry.get(solo["id"]).board.move_stack), 1)
        # Bad choices.
        for white, black in [("Mallory", "Olly"), ("human", "Olly"), ("ab5", "Olly"), ("", "")]:
            res, body = self.request("POST", "/api/games", {"white": white, "black": black}, cookie=gideon)
            self.assertEqual(res.status, 400, (white, black, body))
        _, lobby = self.request("GET", "/api/games", cookie=gideon)
        self.assertNotIn("ab5", lobby["bots"])
        self.assertNotIn("human", lobby["bots"])
        res, _ = self.request("GET", "/api/games/nosuchgame/state", cookie=gideon)
        self.assertEqual(res.status, 404)

    def test_body_limit(self):
        cookie = self.login("Gideon")
        res, _ = self.request("POST", "/api/games", {"white": "Gideon", "black": "Olly", "x": "y" * 10000},
                              cookie=cookie)
        self.assertEqual(res.status, 413)


if __name__ == "__main__":
    unittest.main()
