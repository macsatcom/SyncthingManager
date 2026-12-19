# SyncthingManager

Central web UI for managing multiple Syncthing v2 instances (overview/mesh, folder & device edit, pending inbox, new-share wizard).

## Run

    cp .env.example .env           # set SM_PASSWORD (required)
    docker compose up -d --build   # UI on http://<host>:8400 (SM_PORT)

Data lives in `./data/manager.db` (`SM_DB_PATH`). The compose file uses `network_mode: host`, so `localhost` ports
(including SSH tunnels) are reachable from the app. The container runs as uid 1000; when upgrading from the POC (which ran
as root) run `sudo chown -R 1000:1000 data` once. The database schema upgrades itself on start.

### Development

The dev override mounts the source at `/src` (code edits need only a restart), installs test dependencies and uses
password `dev`:

    docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build
    docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm app pytest -q

Dependencies are pinned in `requirements.lock`; after changing `pyproject.toml`, regenerate it with `pip freeze` from a clean install.

## Security

- The UI is protected by a single password (`SM_PASSWORD` in `.env`). Sessions are signed cookies valid for
  `SM_SESSION_HOURS` (default 7 days); changing the password logs everyone out. Repeated wrong passwords from one address
  are throttled (5 per 5 minutes).
- Intended for a trusted LAN or behind a reverse proxy. Plain HTTP is supported; use an SSH tunnel or a TLS proxy if the
  path isn't trusted. When the proxy serves HTTPS, set `SM_COOKIE_SECURE=1`.
- **Reverse proxy must preserve the `Host` header** - cross-site POSTs are rejected by comparing `Origin` with `Host`.
  nginx example:

      location / {
          proxy_pass http://127.0.0.1:8400;
          proxy_set_header Host $host;
          proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
          proxy_set_header X-Forwarded-Proto $scheme;
          proxy_buffering off;          # live updates (server-sent events)
          proxy_read_timeout 1h;
      }

  With a proxy on the same host, consider `SM_HOST=127.0.0.1`. `SM_FORWARDED_ALLOW_IPS` lists the proxies trusted for
  `X-Forwarded-*` (default `127.0.0.1`). If the proxy runs on another machine, add its IP; otherwise all users share one
  login-throttle bucket. Don't use `*` unless the port is reachable only through the proxy - clients could fake their
  address and bypass the throttle.
- Logging out removes the cookie from the browser; to revoke all sessions (e.g. a leaked cookie) change `SM_PASSWORD`.
- Syncthing API keys are stored unencrypted in `data/manager.db`; anyone with that file controls every registered
  instance. Keep `data/` (and backups) readable only by the owner.
- `/healthz` is public (no data), for health checks.

## Instance stats

The instance Overview tab shows CPU count, total RAM, hashing speed and platform, plus 24h / 7d graphs of Syncthing's
memory use, traffic in/out, data synced and data still to sync; the overview cards show a one-line summary. Readings are
taken from the Syncthing API every 5 minutes (first one ~30 s after start) and kept for 7 days; offline periods show as gaps.

Syncthing does not report CPU usage, RAM in use on the machine, or free disk space. It only raises an "insufficient
space" folder error once free space drops below the folder's `minDiskFree` (default 1%) and then stops syncing that
folder; raise `minDiskFree` in the folder settings to get that warning earlier.

## Backups

`python -m app.backup [dest_dir]` writes a consistent copy of the database (safe while the app runs) to
`data/backups/manager-YYYYmmdd-HHMMSS.db` (mode 0600) and keeps the newest 14. Nightly via host cron:

    0 3 * * * cd /path/to/SyncthingManager && docker compose exec -T app python -m app.backup

Copy `data/backups` off the machine. If you use Signal, also back up `data/signal` (stop `signal-api` first).
Restore: stop the app, replace `data/manager.db` with a backup (remove any `manager.db-wal`/`-shm`), start it.

## Add an instance

UI → Instances → New. Fields: name, base URL (e.g. `http://localhost:8384`), API key (Syncthing GUI → Actions → Settings),
Host header, optional `peer_address` (what *other* instances should dial, e.g. `tcp://host:22000`; default `dynamic`),
optional base folder (suggested wizard path root). Use "Test" before saving.

### Tunnels / Host header
Remote instances: `ssh -N -L 18384:localhost:8384 user@host`, then base URL `http://localhost:18384`.
Syncthing rejects unknown `Host` headers with 403 "Host check error", so the app sends the instance's `host_header`
(default `localhost`) regardless of the URL used. Set it to whatever Syncthing's GUI accepts (e.g. its real hostname).

## Integration setup (real Syncthing)

    docker compose -f docker-compose.test.yml up -d
    docker compose up -d --build

Register: A = `http://localhost:18384`, key `key-a`, peer_address `tcp://st-a:22000`, base folder `/var/syncthing`;
B = `http://localhost:28384`, key `key-b`, peer_address `tcp://st-b:22000`, base folder `/var/syncthing/other`.
Then run the wizard. Tear down: `docker compose -f docker-compose.test.yml down -v`.

## Notification channels

UI → Notifications → Channels. Each channel is enabled per notification type in Notifications → Settings (new channels start unticked).

**Telegram:** talk to @BotFather, `/newbot`, copy the token. Send any message to your bot, then get your chat id from
`https://api.telegram.org/bot<TOKEN>/getUpdates` (`message.chat.id`) or from @userinfobot. Add a Telegram channel with token + chat id, then press Test.

**Signal** (via a local signal-cli REST API container):

    docker compose --profile signal up -d signal-api

Open http://127.0.0.1:9922/v1/qrcodelink?device_name=syncthingmanager and scan it in the Signal app (Settings → Linked devices).
Add a Signal channel: API URL `http://127.0.0.1:9922` (the app uses host networking), from = your number, to = recipient number(s)
(one per line). Sending to yourself shows up as "Note to Self".
Group recipients are `group.<id>`; ids containing `+` or `/` (some base64 ids) can't be used via Apprise.

**SMS gateway** ([sms-gateway-sim7600](https://github.com/macsatcom/sms-gateway-sim7600)):
add an "SMS gateway" channel with the gateway URL (use the restricted port, e.g. `http://host:8007`), an API key from the gateway's
`API_KEYS`, and recipients in international format (`+4512345678`, one per line). Messages over 160 characters are split by the gateway into several SMS.
Test shows modem registration and signal, then sends a test SMS to every recipient.

**Custom:** any [Apprise URL](https://github.com/caronc/apprise/wiki).
