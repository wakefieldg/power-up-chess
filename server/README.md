# Power-Up Chess game server

A password-protected web server for many concurrent games, for a fixed set
of named users (Gideon and Olly by default) who share one password. Two
users can play each other from their own browsers; you can also play a bot,
play both sides yourself, or watch a bot game. The lobby on the left lists
the live games; click one to switch the board to it. Each game has its own
link (`/#g=<id>`).

Standard library only. Nothing is installed: start it when you want it and
press Ctrl-C to stop it. Games live in memory and are gone after a restart.

## Run it

From the repo root, in one terminal:

    (cd engine && make libpup.so)          # once: fast C search for the bots
    PYTHONPATH=. python3 -m server         # prompts for the password

or non-interactively: `PUP_PASSWORD='...' PYTHONPATH=. python3 -m server`.

It listens on 127.0.0.1:8001 only. Options: `--users` (`Gideon,Olly`:
the names on the login page), `--port`, `--max-games` (20),
`--max-bot-depth` (4; 5 is slow), `--finished-minutes` (60: a game that has
ended, by checkmate, stalemate, a draw or resignation, is cleared this long
after it ends). Unfinished games are never cleared, however long they sit
idle; they only go when the server stops.

## Put it on the internet (Tailscale Funnel)

In a second terminal:

    tailscale funnel 8001

This prints a public `https://<machine>.<tailnet>.ts.net/` URL and serves it
until you press Ctrl-C. No router port forwarding is needed and your home IP
is not exposed. The first time, Tailscale may ask you to enable Funnel for
the tailnet (it prints a link). Stopping the command removes the public URL.

## Playing

- **Log in** by choosing your name and entering the shared password.
- **New game**: White and Black are each a person or a bot. Put yourself on
  a side to play it; put the other person on the other side to play them.
  Pick yourself for both sides to play alone, or two bots to watch. The
  line under the selectors says what you will be doing.
- **Seats belong to people**, not browsers: log in on another device and
  your games are still yours. Anyone logged in can watch any game.
- **Your move**: the lobby marks games waiting for you, and the tab title
  shows how many, e.g. `(2) Power-Up Chess`.
- **Undo**: free against a bot or when you play both sides. Between two
  people it is a takeback request that the other accepts with their own
  button.

## Security notes

- One shared password for all users; the name chosen at login only says who
  you are (anyone with the password can log in as either user). Only a
  salted PBKDF2 hash is kept in memory. Sessions are HMAC-signed, HttpOnly,
  Secure, SameSite=Lax cookies carrying the user name, valid for 7 days and
  signed with a key made at start-up, so a restart logs everyone out.
- Failed logins are limited per client IP (5 per 15 minutes) and overall
  (30 per 15 minutes). Behind the tunnel the client IP is taken from the
  `X-Forwarded-For` header, and only when the connection comes from
  localhost. The overall limit means a flood of bad guesses can block new
  logins for 15 minutes; existing sessions keep working.
- The logged-in user decides who may move which colour: a seat belongs to
  the user named for it when the game was created.
