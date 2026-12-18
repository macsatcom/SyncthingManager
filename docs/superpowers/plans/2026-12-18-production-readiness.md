# Production Readiness Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Take SyncthingManager from POC to a deployable 1.0: password-protected UI, safe schema evolution, a production container, sane logging, backups, and pinned dependencies.

**Architecture:** A single shared password from `.env` (`SM_PASSWORD`) protects everything except `/login`, `/static/*` and `/healthz`. Sessions are stateless, HMAC-signed cookies (stdlib only). The key is a random secret kept in the DB plus the password, so changing the password logs everyone out. Schema versioning uses SQLite `PRAGMA user_version`. Production compose is the default; the current dev workflow (source mount, dev deps) moves to an override file.

**Tech Stack:** FastAPI, Jinja2/HTMX, SQLite, Docker Compose, pytest (+respx).

**Spec:** This plan (from the chat on 2026-12-18). Deployment assumptions from the user: either a trusted LAN or behind a reverse proxy; plain HTTP is acceptable (tunnels possible); password set in `.env`.

## Global Constraints

- Everything runs in Docker. Tests: `docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm app pytest` (after Task 3; before it, `docker compose run --rm app pytest`).
- No new runtime dependencies for auth. Use stdlib `hmac`, `hashlib`, `secrets`.
- HTTP is supported. The `Secure` cookie flag is opt-in via `SM_COOKIE_SECURE=1`, default off.
- Keep `network_mode: host` (needed for tunnels/localhost instances).
- Env vars: `SM_PASSWORD` (required to start via `python -m app.main`), `SM_COOKIE_SECURE` (default `0`), `SM_SESSION_HOURS` (default `168`), `SM_HOST` (default `0.0.0.0`), `SM_PORT` (default `8400`), `SM_LOG_LEVEL` (default `INFO`), `SM_FORWARDED_ALLOW_IPS` (default `127.0.0.1`).
- `create_app(Settings(password=None))` means auth disabled, so the existing tests keep working. Only the `__main__` entrypoint refuses to start without a password.
- Out of scope: multi-user/roles, TLS termination, encrypting API keys at rest, CI (no git remote configured).

## Review Focus

1. **HTMX/SSE after the session expires:** a background `hx-get` (e.g. `/errors/badge`) must not swap the login page into a fragment. Expect 401 + `HX-Redirect: /login`. Tested in Task 1.
2. **Open redirect via `next=`:** `/login?next=//evil.com` or `next=http://evil` must redirect to `/`. Tested in Task 1.
3. **Existing POC database upgraded in place:** an existing `manager.db` with data (user_version 0) must migrate without data loss. Tested in Task 2.
4. **Login brute force on the LAN:** repeated wrong passwords must be throttled. Expect 429 after 5 failures per client IP within 5 minutes. Tested in Task 1.
5. **Behind a reverse proxy:** the CSRF guard compares `Origin` to `Host`, so the proxy must preserve `Host`. Document it (Task 3), and make sure the login POST passes the CSRF guard with a same-origin `Origin`. Tested in Task 1.

---

### Task 1: Password authentication

**Files:**
- Create: `app/auth.py`, `app/routes/auth.py`, `app/templates/login.html`, `tests/test_auth.py`
- Modify: `app/settings.py`, `app/main.py`, `app/templates/base.html` (logout link in nav), `app/static/app.css` (login form, minimal)

**Interfaces:**
- Produces:
  - `Settings.password: str | None` (env `SM_PASSWORD`, empty → `None`), `Settings.cookie_secure: bool` (`SM_COOKIE_SECURE=="1"`), `Settings.session_hours: int` (`SM_SESSION_HOURS`, 168).
  - `app/auth.py`:
    - `COOKIE = "sm_session"`
    - `make_token(key: bytes, now: float, hours: int) -> str`: format `"{expiry_int}.{hexdigest}"`, HMAC-SHA256 over the expiry string.
    - `check_token(key: bytes, token: str | None, now: float) -> bool`: constant-time compare, rejects expired or malformed tokens.
    - `session_key(secret: bytes, password: str) -> bytes`: `hmac(secret, password.encode(), sha256).digest()`.
    - `check_password(given: str, expected: str) -> bool`: `hmac.compare_digest` on UTF-8 bytes.
    - `safe_next(n: str | None) -> str`: returns `n` only if it starts with `/` and not `//` or `/\`; otherwise `"/"`.
    - `class LoginThrottle(max_failures=5, window_s=300)` with `blocked(ip, now) -> bool` and `fail(ip, now)`; `reset(ip)` on success. In-memory.
  - The session secret is stored in the `meta` table created in Task 2. Until Task 2 lands, generate it with `secrets.token_bytes(32)` at `create_app` time and keep it in `app.state.session_secret`. Task 2 makes it persistent.
- Middleware (in `create_app`, registered so it runs after `csrf_guard`): if `settings.password` is set and the path is not `/login`, `/healthz`, or under `/static/`, and the cookie fails `check_token`:
  - request has `HX-Request` header → 401, header `HX-Redirect: /login`
  - path `/events` (SSE) → 401
  - otherwise → 303 to `/login?next=<path+query>`
- Routes: `GET /login` (form; redirects to `/` if already logged in), `POST /login` (form field `password`, hidden `next`), `POST /logout` (clears the cookie, 303 to `/login`). The cookie is `HttpOnly`, `SameSite=Lax`, `Path=/`, `Max-Age=session_hours*3600`, and `Secure` only if `cookie_secure`.

- [ ] **Step 1: Write the failing tests** in `tests/test_auth.py` with a helper `client(tmp_path, password="pw")` building `create_app(Settings(db_path=..., password=password))`:
  - `test_token_roundtrip`: `check_token(k, make_token(k, 1000, 1), 1000+3599)` is True; at `1000+3601` it is False; with another key False; `"garbage"`/`None` False.
  - `test_safe_next`: `"/x?a=1"`→`"/x?a=1"`; `"//evil.com"`, `"/\\evil"`, `"http://evil"`, `None` → `"/"`.
  - `test_unauthenticated_page_redirects`: `GET /instances` → 303, `location == "/login?next=/instances"`.
  - `test_htmx_unauthenticated_gets_401`: `GET /errors/badge` with `HX-Request: true` → 401 and `HX-Redirect == "/login"`.
  - `test_healthz_and_static_public`: `/healthz` → 200; `/static/app.css` → 200.
  - `test_login_wrong_password`: POST → 200 re-rendered form containing `"Wrong password"`, no `sm_session` cookie.
  - `test_login_success_sets_cookie_and_redirects`: POST `password=pw, next=/pending` with `Origin: http://testserver` → 303 to `/pending`; then `GET /instances` → 200.
  - `test_login_rejects_open_redirect`: `next=//evil.com` → location `/`.
  - `test_logout_clears_session`: after login, POST `/logout` → 303; `GET /instances` → 303 to login.
  - `test_throttle`: 5 wrong POSTs, then the 6th (even with the right password) → 429.
  - `test_password_change_invalidates`: log in, then build a new app on the same DB with `password="other"` and reuse the cookie → 303 to login. (Fully meaningful only after Task 2; mark it `xfail` until then, or put it in Task 2.)
  - `test_auth_disabled_when_no_password`: `password=None` → `GET /instances` 200.
  - `test_cookie_flags`: the `Set-Cookie` header contains `HttpOnly`, `SameSite=lax`, and no `Secure`; with `cookie_secure=True` it contains `Secure`.
- [ ] **Step 2: Run** `docker compose run --rm app pytest tests/test_auth.py -v`. Expected: FAIL (import errors).
- [ ] **Step 3: Implement** `app/auth.py`, the settings fields, the middleware, `app/routes/auth.py`, `login.html` (extends nothing; standalone page using `app.css`; one password field with `autofocus`, `autocomplete="current-password"`), and a logout button form in the `base.html` nav, shown only when `request.app.state.settings.password`.
- [ ] **Step 4: Run** the full suite. Expected: all pass (existing tests use `password=None`).
- [ ] **Step 5: Commit** `feat: password authentication (SM_PASSWORD)`.

### Task 2: Schema versioning and persistent session secret

**Files:**
- Create: `app/migrations.py`, `tests/test_migrations.py`
- Modify: `app/main.py` (call `migrate` first in `create_app`), `app/db.py` and `app/notify/store.py` (remove their `CREATE TABLE` blocks), `tests/conftest.py` (`store` fixture runs `migrate` first), plus any tests constructing `InstanceStore`/`NotifyStore` directly (`grep -rn "Store(" tests`).

**Interfaces:**
- Produces:
  - `migrate(path: str) -> int`: applies pending migrations in order, each one in a transaction followed by `PRAGMA user_version = N`. Returns the final version.
  - `MIGRATIONS: list[Callable[[sqlite3.Connection], None]]`. Index 0 is v1 = the exact current schema of `instances`, `notify_kv`, `notifications`, `notify_channels`, using `CREATE TABLE IF NOT EXISTS`, so POC databases adopt it as-is. Index 1 is v2 = `CREATE TABLE meta (key TEXT PRIMARY KEY, value BLOB NOT NULL)`.
  - `get_or_create_secret(path: str) -> bytes`: reads `meta['session_secret']` or inserts `secrets.token_bytes(32)`.
  - `create_app` sets `app.state.session_secret = get_or_create_secret(settings.db_path)`. This replaces the Task 1 placeholder.
  - Also sets `PRAGMA journal_mode=WAL` once in `migrate` (concurrent reads from SSE/listeners plus writes).

- [ ] **Step 1: Write failing tests:**
  - `test_fresh_db_reaches_latest`: `migrate(p) == len(MIGRATIONS)`; all five tables exist.
  - `test_poc_db_upgraded_without_data_loss`: create the old schema by hand (copy the POC DDL into the test), insert one instance and one notification, then `migrate` → rows still there and `user_version == 2`.
  - `test_migrate_idempotent`: running twice gives the same version and no error.
  - `test_secret_persistent`: two calls to `get_or_create_secret` return equal 32-byte values.
  - Move `test_password_change_invalidates` here (remove `xfail`), and add `test_session_survives_restart`: log in, build a new app on the same DB with the same password, and the cookie still works.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** and remove the DDL from the stores.
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat: versioned SQLite migrations, persistent session secret`.

### Task 3: Production container, configuration and logging

**Files:**
- Modify: `Dockerfile`, `docker-compose.yml`, `app/main.py`, `app/settings.py`, `.gitignore`, `README.md`, `AGENTS.md`
- Create: `docker-compose.dev.yml`, `.env.example`, `requirements.lock`, `tests/test_main.py`

**Interfaces:**
- Produces:
  - `Settings.host` (`SM_HOST`), `Settings.log_level` (`SM_LOG_LEVEL`), `Settings.forwarded_allow_ips` (`SM_FORWARDED_ALLOW_IPS`).
  - `app/main.py: main() -> None`: configures `logging.basicConfig(level=..., format="%(asctime)s %(levelname)s %(name)s: %(message)s")`. Exits with `SystemExit("SM_PASSWORD is not set ...")` when `settings.password` is None. Creates the data dir. Runs uvicorn with `host`, `port`, `proxy_headers=True`, `forwarded_allow_ips`, `log_level`. `if __name__ == "__main__": main()`.
- Dockerfile: `ARG INSTALL_DEV=0`. Install from `requirements.lock` (`pip install -r requirements.lock`, plus `.[dev]` only when `INSTALL_DEV=1`). Create user `app` (uid 1000) and `USER app`. Use `HEALTHCHECK CMD python -c "import urllib.request,os;urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"SM_PORT\",\"8400\")}/healthz')"`.
- `docker-compose.yml` (prod): `build: .`, `network_mode: host`, `env_file: .env`, `restart: unless-stopped`, volume `./data:/data` only, no `/src` mount; signal-api profile unchanged.
- `docker-compose.dev.yml`: `build.args.INSTALL_DEV: "1"`, volume `./:/src`, `working_dir: /src`, `environment: SM_PASSWORD: dev`.
- `requirements.lock`: generate with `docker compose run --rm app pip freeze --exclude syncthing-manager` from a clean non-dev build, committed.
- `.env.example`: every `SM_*` variable from Global Constraints, with comments. `.gitignore` adds `.env`.

- [ ] **Step 1: Write failing tests** in `tests/test_main.py`:
  - `test_main_refuses_without_password(monkeypatch)`: unset `SM_PASSWORD` → `pytest.raises(SystemExit)` from `main()`, with `uvicorn.run` monkeypatched to fail if called.
  - `test_main_passes_settings_to_uvicorn(monkeypatch, tmp_path)`: set the env vars, capture the `uvicorn.run` kwargs, and assert `host`, `port`, `proxy_headers is True`, `forwarded_allow_ips`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** `main()`/settings, then the Docker/compose files and `.env.example`.
- [ ] **Step 4: Verify:**
  - Dev suite: `docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm app pytest`. Expected: PASS.
  - Prod: `cp .env.example .env`, set a password, `docker compose up -d --build`. `docker compose ps` shows `healthy`. `curl -si localhost:8400/instances` gives 303 to `/login`. `docker compose exec app id -u` gives 1000. `docker compose exec app pip show pytest` is not found.
  - Without a password: the container exits and the logs show the SM_PASSWORD message.
- [ ] **Step 5: Docs.**
  - README: drop "(POC)"; rewrite Security (password via `.env`, LAN or reverse proxy, HTTP acceptable/tunnel; the proxy **must preserve the `Host` header**, or else CSRF rejects POSTs; nginx `proxy_set_header Host $host;` example; set `SM_COOKIE_SECURE=1` when the proxy serves HTTPS; API keys are stored in plain text in `data/`, so protect that directory).
  - Run/dev commands use the dev override.
  - AGENTS.md: update the test/run commands and note `password=None` disables auth in tests.
  - Note that data written by the old root container may need `sudo chown -R 1000:1000 data`.
- [ ] **Step 6: Commit** `feat: production container, .env config, logging`.

### Task 4: Backups

**Files:**
- Create: `app/backup.py`, `tests/test_backup.py`
- Modify: `README.md` (Backups section)

**Interfaces:**
- Produces: `backup(db_path: str, dest_dir: str, keep: int = 14, now: datetime | None = None) -> str`. Uses `sqlite3.Connection.backup` (safe while the app is running with WAL) to write `manager-YYYYmmdd-HHMMSS.db` into `dest_dir` (created if missing, file mode 0600). Deletes the oldest `manager-*.db` beyond `keep`. Returns the path. Plus a CLI: `python -m app.backup [dest_dir]` (default `/data/backups`).

- [ ] **Step 1: Write failing tests:**
  - `test_backup_is_valid_copy`: migrated DB with one instance → the backup opens and contains it.
  - `test_backup_rotation`: 4 backups with `keep=2` and distinct `now` values → 2 files remain, the newest two.
  - `test_backup_mode_0600`.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS. Manual check: `docker compose exec app python -m app.backup` creates a file in `./data/backups`.
- [ ] **Step 5: README.** Add a host cron example `0 3 * * * cd /path && docker compose exec -T app python -m app.backup`, and say to back up `data/signal` too if Signal is used (stop `signal-api` or copy while it's idle).
- [ ] **Step 6: Commit** `feat: online SQLite backup with rotation`.

### Task 5: Release 1.0.0

**Files:**
- Modify: `pyproject.toml` (`version = "1.0.0"`), `app/main.py` (`FastAPI(version=...)` from `importlib.metadata`, falling back to `"dev"`), `app/templates/base.html` (version shown small in the nav footer), `/healthz` (returns `{"ok": true, "version": ...}`)
- Create: `CHANGELOG.md` (1.0.0: auth, migrations, prod container, backups; upgrade notes: create `.env`, chown `data`, the dev compose override)

- [ ] **Step 1: Write a failing test**, `test_healthz_reports_version`: `"version" in r.json()`.
- [ ] **Step 2: Implement it, then run the full suite.** Expected: PASS.
- [ ] **Step 3: End-to-end check** against `docker-compose.test.yml` (README "Integration setup"). Log in, confirm the overview loads, SSE updates arrive (pause a folder on st-a and watch the UI), and the wizard and a notification channel test still work.
- [ ] **Step 4: Commit and tag** `git commit -m "release: 1.0.0"` and `git tag v1.0.0`.
