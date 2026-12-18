# DEPLOY-SMA — SimpleLogin (`simplelogin`)

Upstream: `https://github.com/simple-login/app` — baseline tag **`v4.85.1`** (`843e20636b7821bf48fae5870752972b000a3c1a`)  
Fork: `https://github.com/sma-rl-dev/simplelogin` (branch `tester-env-baseline`)

## Quick Start

```bash
./tester-env deploy    # Build image from source, start postgres+redis+web, run alembic migrations, seed acme-studio baseline
./tester-env seed      # Idempotently flush Redis + TRUNCATE tables and re-populate acme-studio baseline
./tester-env verify    # Verify DB, Redis, model counts, VERIFY FINGERPRINT, HTTP login, and seeded dashboard views
./tester-env reset     # Stop and remove containers + volumes (docker compose down -v --remove-orphans; image preserved)
```

Other lifecycle commands:

```bash
./tester-env stop      # Stop and remove containers while preserving data volumes
./tester-env status    # Show compose status, healthcheck HTTP code, URLs, credentials, and image tag
./tester-env logs      # Tail container logs (optionally pass service: web | postgres | redis)
./tester-env help      # Show CLI usage and environment variables
```

All commands accept `--run-id <id>` and `--port <port>`.

## Environment Variables & Defaults

| Variable | Default | Purpose |
|---|---|---|
| `IMAGE_TAG` | `tester-env-simplelogin:dev` | Content-addressed Docker image tag for `web` (`RUN_ID` is never baked into the image name) |
| `RUN_ID` / `TESTER_ENV_RUN_ID` | _(empty)_ | Scopes compose project (`tester-env-simplelogin-<RUN_ID>`), containers, and volumes (`--run-id`) |
| `PORT` | `18680` | Host port mapped to container port `7777` (`--port`) |
| `TESTER_ENV_BROWSER_ORIGIN` | `http://localhost:${PORT}` | Browser-visible `URL` origin; its hostname is automatically appended to `ALLOWED_REDIRECT_DOMAINS` |
| `SL_ADMIN_EMAIL` | `admin@sl.lan` | Seeded admin login email |
| `SL_ADMIN_PASSWORD` | `Password123!` | Seeded admin login password |
| `SL_ADMIN_NAME` | `Admin User` | Seeded admin display name |
| `EMAIL_DOMAIN` | `sl.lan` | Primary SimpleLogin alias domain |
| `FLASK_SECRET` | `tester_env_simplelogin_flask_secret_0000000000000000000000000000` | Fixed Flask secret for deterministic sessions/tokens |

## Build & Runtime Architecture

- **`Dockerfile.tester-env`**: Multi-stage source build:
  1. `node:10.17.0-alpine` installs `static/package*.json` via `npm ci`.
  2. `ubuntu:22.04` installs system build/runtime packages and `uv` `0.10.12` (SHA256-verified), installs the managed Python from `.python-version` and locked dependencies via `uv sync --locked --no-install-project`, copies editable source + built `static/node_modules`, and precompiles Python bytecode with `compileall`.
  3. Runs Gunicorn (`wsgi:app -b 0.0.0.0:7777 -w 2 --timeout 15`).
- **`docker-compose.tester-env.yml`**: Three-service stack:
  - `postgres` (`postgres:14.5`, internal only, DB/user/pass `simplelogin`, volume `postgres-data`)
  - `redis` (`redis:7.0.4`, internal only, `MEM_STORE_URI=redis://redis:6379/0`)
  - `web` (`${IMAGE_TAG:-tester-env-simplelogin:dev}`, port `${PORT:-18680}:7777`, volume `upload-data:/code/static/upload`, healthcheck `GET /health`)
- **Offline / deterministic flags**: `LOCAL_FILE_UPLOAD=1`, `NOT_SEND_EMAIL=1`, `DISABLE_ONBOARDING=1`, `DISABLE_REGISTRATION=1`, `DISABLE_RATE_LIMIT=1`, `METRICS_BACKENDS=noop`, `NAMESERVERS=127.0.0.1`, `GNUPGHOME=/tmp/sl-gnupg`, and repo-local deterministic keys in `local_data/` (`dkim.key`, `jwtRS256.key`, `jwtRS256.key.pub`, `words.txt`).

## Credentials & `acme-studio` Seed Summary

- **Admin credentials**: `admin@sl.lan` / `Password123!` (`activated=True`, `is_admin=True`, `lifetime=True`, `intro_shown=True`).
- **Idempotency**: `tester-env-seed.py` flushes Redis (`r.flushdb()`) and runs `TRUNCATE TABLE ... RESTART IDENTITY CASCADE` on all `public` tables except `alembic_version`, then inserts deterministic entities with frozen UTC timestamps anchored at `2026-12-01T08:00:00+00:00`.
- **Seeded entities** (contract in `tester-env-seed.json`):
  - **Mailboxes (3, all verified)**: `admin@sl.lan` (default), `work-inbox@sl.lan`, `billing-inbox@sl.lan`
  - **Custom domains (2)**: `acme-studio.lan` (`verified=True`, `ownership_verified=True`, `catch_all=True`, 5 aliases) and `staging-mail.lan` (unverified, 0 aliases)
  - **Directories (2)**: `newsletters` (1 alias: `newsletters/weekly-digest@sl.lan`) and `shopping` (0 aliases)
  - **Aliases (10 total: 9 enabled, 1 disabled, 2 pinned)**:
    - `@sl.lan`: `simplelogin-newsletter@sl.lan`, `legacy-forum@sl.lan` (disabled), `payroll-portal@sl.lan` (unique search match for `payroll`), `cloud-storage@sl.lan`, `newsletters/weekly-digest@sl.lan`
    - `@acme-studio.lan`: `billing@acme-studio.lan` (pinned), `github@acme-studio.lan` (pinned), `design-ops@acme-studio.lan`, `support@acme-studio.lan`, `aws-alerts@acme-studio.lan`
  - **Contacts (6) & EmailLog (10)**: 6 forwarded, 2 replies/sent, 2 blocked (including blocked contact `deals@promo-blast.example` on `newsletters/weekly-digest@sl.lan`)
  - **API keys (2)**: `Acme CLI Automation` (used 14 times) and `Firefox Browser Extension` (never used)
- **Fingerprints**:
  - `SEED FINGERPRINT`: `58e897257172637a7ac4765778fc0ffa33c84b74ceece76a823bc3b400f085ed`
  - `VERIFY FINGERPRINT`: `aa847dccda3a2697e831c01f1777bfe50df76c74cbc6c7cc4f3ddec0742aa1fe`

## Browser Verification Paths

Verified in Chromium via `http://host.docker.internal:18680/` (and checked by `./tester-env verify` across `localhost:<PORT>`, `host.docker.internal:<PORT>`, and `TESTER_ENV_BROWSER_ORIGIN`):

- `/auth/login` -> CSRF form login -> `/dashboard/` (stats: `Aliases=10`, `Forwarded=6`, `Replies/Sent=2`, `Blocked=2`)
- `/dashboard/?query=payroll` (matches only `payroll-portal@sl.lan`)
- `/dashboard/?filter=disabled` (`legacy-forum@sl.lan`), `/dashboard/?filter=pinned` (`billing@acme-studio.lan`, `github@acme-studio.lan`)
- `/dashboard/?filter=mailbox:<id>`, `/dashboard/?filter=directory:<id>`
- `/dashboard/mailbox`, `/dashboard/custom_domain`, `/dashboard/directory`, `/dashboard/api_key`
- `/dashboard/alias_contact_manager/<id>/`, `/dashboard/alias_log/<id>`
- `/dashboard/setting`, `/dashboard/account_setting`

## Reset Path

```bash
./tester-env reset --run-id <id> --port <port>
```

Runs `docker compose -p "tester-env-simplelogin[-<id>]" -f docker-compose.tester-env.yml down -v --remove-orphans`, removing containers and named volumes (`postgres-data`, `upload-data`) while keeping the `IMAGE_TAG` image intact for parallel/subsequent runs.

## Timings & Caveats

- **Observed timings** (v4.85.1): cold build `~117s`, incremental template rebuild `~10.8s`, cache-hit rebuild `~1.7s`, `deploy` `~15.5s`, `reset` `~1.75s`.
- **Migrations**: `deploy` runs `/code/.venv/bin/alembic upgrade head` directly before starting `web` (not `flask db upgrade`), then executes `seed`.
- **Offline DNS/email**: `acme-studio.lan` is pre-verified in PostgreSQL and `NOT_SEND_EMAIL=1` / `NAMESERVERS=127.0.0.1` prevent outbound SMTP or DNS lookups.
- **Origin & cookies**: `ALLOWED_REDIRECT_DOMAINS` dynamically trusts `localhost`, `127.0.0.1`, `host.docker.internal`, `172.17.0.1`, `172.16.0.1`, plus the `TESTER_ENV_BROWSER_ORIGIN` host, and `verify` asserts session cookies do not set `Secure` on plain HTTP origins.
