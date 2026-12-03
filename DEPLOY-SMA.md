# DEPLOY-SMA — simplelogin (SMA tester-env deployment)

Upstream: https://github.com/simple-login/app, baseline tag **v4.83.8**
(commit `f5c0ed6ed115a498042450502d1326ba112e3a40`, branch `tester-env-baseline`).

## Quick start

```bash
./tester-env reset && ./tester-env deploy && ./tester-env seed && ./tester-env verify
```

- `reset` — `docker compose down -v` (containers + `pgdata`/`pgp`/`uploads`
  volumes removed, image kept); clean slate.
- `deploy` — build the app image from the editable checkout with upstream's
  own multi-stage `Dockerfile` (node:10 npm ci static deps -> ubuntu:22.04 +
  `uv sync --locked`), start the digest-pinned `postgres:16-alpine`, run DB
  migrations + app init, start gunicorn, wait for it to answer. The database
  is **empty** after deploy.
- `seed` — deterministic seed on an empty database only (refuses non-empty):
  app-native `flask dummy-data` (creates the john@wick.com admin) followed by
  the deterministic polish pass `seed_polish.py` (stable alias names, notes,
  pinned alias, work mailbox, frozen timestamps, sha256 SEED FINGERPRINT).
- `verify` — HTTP assertions exactly as a browser agent would see them:
  login, dashboard stats, full 36-alias manifest with enabled/disabled/pinned
  states, unique search phrase, custom domains, directories, mailboxes
  (facts in `tester-env-seed.json`).
- `stop` / `logs` / `status` / `help` — lifecycle helpers; `stop` preserves
  data (restart with `./tester-env deploy`).

## Build & runtime (docker-compose.tester-env.yml)

- Compose project `tester-env-simplelogin` (`--run-id <id>` / `RUN_ID` suffixes
  the project name for parallel runs; it never scopes the image name).
- Image `tester-env-simplelogin:dev` (override via `IMAGE_TAG`; `scripts/rl-env`
  exports a content-addressed tag). App built from the repo's own Dockerfile.
- `db`: `postgres:16-alpine@sha256:16bc17c64a573ef34162af9298258d1aec548232985b33ed7b1eac33ba35c229`
  (digest-pinned, deterministic across resets), credentials `myuser`/`mypassword`,
  database `simplelogin`, volume `pgdata`.
- App host port **8140 -> 7777** (override via `--port` / `PORT`).
- `URL` (required by `app/config.py`) defaults from
  `TESTER_ENV_BROWSER_ORIGIN` so absolute links work from the runner's
  browser container; falls back to `http://localhost:${PORT}`.
- Environment (compose `environment:`):
  - `DB_URI=postgresql://myuser:mypassword@db:5432/simplelogin` (the compose
    postgres, not a host DB)
  - `FLASK_SECRET=simplelogin-tester-flask-secret-0123456789abcdef` — fixed so
    sessions/tokens survive rebuilds over the same data volume
    (MAILBOX_SECRET etc. are derived from it)
  - `NOT_SEND_EMAIL=true` — email is logged, not sent
  - `LOCAL_FILE_UPLOAD=1` — uploads stay in the compose `uploads` volume
  - `DISABLE_ALIAS_SUFFIX=1` — deterministic alias names
  - `EMAIL_DOMAIN=sl.lan`, `SUPPORT_EMAIL=support@sl.lan`,
    `EMAIL_SERVERS_WITH_PRIORITY=[(10, "sl.lan.")]`, `GNUPGHOME=/data/pgp`
  - **No hCaptcha secret** (login works without captcha); `MEM_STORE_URI`
    deliberately unset (no Redis needed).
- No subnet is pinned: the Docker default address pool is used, so nothing
  collides with the host LAN in 192.168.0.0/16.

## Gunicorn override (do not lose)

Upstream's Dockerfile CMD runs `gunicorn wsgi:app -b 0.0.0.0:7777 -w 2
--timeout 15` — two **sync** workers with a 15 s timeout. Browser/GUI-agent
clients hold keep-alive connections and act in multi-second gaps; a sync
worker stuck reading such a connection is SIGKILLed at 15 s
("WORKER TIMEOUT" + 500 "Internal Server Error" on the pending POST).
The compose `command:` overrides it with:

```
gunicorn wsgi:app -b 0.0.0.0:7777 -w 2 -k gthread --threads 4 \
  --timeout 180 --graceful-timeout 30 --keep-alive 5 \
  --worker-tmp-dir /dev/shm
```

gthread workers with a generous timeout and bounded keep-alive absorb that
traffic; 2 workers x 4 threads keep one stuck request from starving the app.
Keep this override in sync with `docker-compose.tester-env.yml`.

## DB init order (NOT flask db upgrade)

This tag registers no `flask_migrate` extension, so `flask db upgrade` fails
(`KeyError: 'migrate'`). `./tester-env deploy` runs, inside the app container:

1. `alembic upgrade head` — migrations (`migrations/env.py` reads `DB_URI`
   from `app.config`, i.e. from this environment)
2. `python init_app.py` — app data init

Upstream's `scripts/docker-entrypoint.sh` only drops privileges; it does not
migrate. Data then comes from `./tester-env seed` (`flask dummy-data` +
`seed_polish.py`) — never from `flask db upgrade`.

## Credentials

- **john@wick.com / password** — activated, `is_admin`, Premium (Paddle
  subscription, next_bill_date frozen to 2099-12-31). Created by upstream's
  `flask dummy-data` (app/fake_data.py), polished by `seed_polish.py`.
- **winston@continental.com / password** — second user, activated, manual
  (premium) subscription.

## Seed data & fingerprint

- Seed = `flask dummy-data` + deterministic polish pass (`seed_polish.py`).
- **SEED FINGERPRINT** `d509e90cc151cb97589e1d02a796c4fb294a190bbdd9601eb66d14d8210d8920`
  — identical across two full reset+deploy+seed+verify cycles.
- Stable seeded facts (full contract in `tester-env-seed.json`):
  - 36 aliases for john@wick.com: 35 enabled, 1 disabled
    (`gaming-forum@sl.lan`), `banking@ab.cd` pinned.
  - Dashboard stats 36/1/0/0 (alias/forward/reply/block).
  - Custom domains `ab.cd` and `old.com`; directories `abcd` and `xyzt`.
  - Mailboxes `john@wick.com` (default), `pgp@example.org` (verified, PGP),
    `john.wick@continental.com` (verified, work).
  - Unique search phrase: `pottery` -> exactly `pottery-class@ab.cd`.
- `seed` refuses a non-empty database, so the deterministic loop is always
  reset -> deploy -> seed -> verify.

## Evidence (acceptance gates, 2026-12-03)

- **Source build PASS**: image built from upstream's own multi-stage
  Dockerfile (node:10 npm ci in static/ -> ubuntu:22.04 + `uv sync --locked`,
  gunicorn `wsgi:app` on :7777); compose overlay app + digest-pinned
  postgres:16-alpine; host port 8140.
- **Browser smoke PASS** (vision browser-checker): login
  john@wick.com/password, dashboard renders, alias `smoke-test-alias@old.com`
  created through the UI and visibly asserted.
- **Seed PASS** (seed-engineer): SEED FINGERPRINT `d509e90c...10d8920`
  identical across two full reset+deploy+seed+verify cycles.
- **Browser seed verification PASS** (vision browser-checker): all facts
  visibly confirmed (stats 36/1/0/0, `pottery` search single match, domains
  ab.cd + old.com, directories abcd + xyzt).
