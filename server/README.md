# Power-Up Chess game server

A password-protected web server for many concurrent games: two humans
(each on their own device), human vs bot, or bot vs bot to watch. The lobby
on the left lists the live games; click one to switch the board to it. Each
game has its own link (`/#g=<id>`), and anyone you send it to still needs the
password.

Standard library only. Nothing is installed: start it when you want it and
press Ctrl-C to stop it. Games live in memory and are gone after a restart.

## Run it

From the repo root, in one terminal:

    (cd engine && make libpup.so)          # once: fast C search for the bots
    PYTHONPATH=. python3 -m server         # prompts for the password

or non-interactively: `PUP_PASSWORD='...' PYTHONPATH=. python3 -m server`.

It listens on 127.0.0.1:8001 only. Options: `--port`, `--max-games` (20),
`--max-bot-depth` (4; 5 is slow), `--idle-minutes` (60: idle or finished
games are cleared after this).

## Put it on the internet (Tailscale Funnel)

In a second terminal:

    tailscale funnel 8001

This prints a public `https://<machine>.<tailnet>.ts.net/` URL and serves it
until you press Ctrl-C. No router port forwarding is needed and your home IP
is not exposed. The first time, Tailscale may ask you to enable Funnel for
the tailnet (it prints a link). Stopping the command removes the public URL.

## Playing

- **New game**: choose White and Black (Human or a bot) and which side you
  play. Only human colours are offered: "Both" seats one device on both
  sides, and a bot vs bot game can only be watched.
- **Joining**: open a game with an open seat and click "Join as ...". Your
  seat is remembered in this browser (localStorage), so reloading keeps it.
  Choose both seats on one device for over-the-board play.
- **Spectating**: any logged-in visitor can watch any game.
- **Undo**: free against a bot. Between two humans it is a takeback request
  that the opponent accepts with their own Undo button.

## Security notes

- One shared password. Only a salted PBKDF2 hash is kept in memory. Sessions
  are HMAC-signed, HttpOnly, Secure, SameSite=Lax cookies valid for 7 days,
  signed with a key made at start-up, so a restart logs everyone out.
- Failed logins are limited per client IP (5 per 15 minutes) and overall
  (30 per 15 minutes). Behind the tunnel the client IP is taken from the
  `X-Forwarded-For` header, and only when the connection comes from
  localhost. The overall limit means a flood of bad guesses can block new
  logins for 15 minutes; existing sessions keep working.
- Seat tokens decide who may move which colour. They are random per seat
  and only sent in the `X-Seat-Token` header.
