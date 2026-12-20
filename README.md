<p align="center">
  <img src="app/static/img/logo.png" alt="Syncthing Manager logo" width="120">
</p>

<h1 align="center">Syncthing Manager</h1>

<p align="center">
  One web dashboard for all your <a href="https://syncthing.net">Syncthing</a> v2 instances: see the whole mesh at a
  glance, edit folders and devices, accept pending requests, share new folders across machines, and get notified when
  something breaks.
</p>

<p align="center">
  <img src="assets/screenshots/overview.png" alt="Overview: instance cards, mesh graph and folder matrix" width="900">
</p>

## Features

- **Overview** – status cards for every instance, a live graph of which devices are connected, and a folder × device
  matrix showing sync state and data still to transfer. Updates live, no reloading.
- **Instances** – add, test and edit connections; per-instance folders, devices, settings, and 24h/7d stats graphs
  (memory, traffic, data synced).
- **Folder & device editing** – change labels, paths, folder type, sharing, versioning, ignore patterns and advanced
  options, with a preview of exactly what will change before it's applied.
- **Pending inbox** – accept or dismiss new device and folder requests from one place.
- **New share wizard** – share a folder between two or more devices in one step; paths are suggested per machine.
- **Errors** – one list of everything that needs attention: unreachable instances, folder errors, failing items,
  discovery/listener problems, missing GUI passwords.
- **Notifications** – a built-in feed plus Telegram, Signal, SMS, MQTT, Kafka or any [Apprise](https://github.com/caronc/apprise/wiki)
  target, with per-type delays, reminders, hourly caps and "resolved" messages that say how long the problem lasted.
- Light and dark theme (follows your system), works on small screens.

<table>
  <tr>
    <td><img src="assets/screenshots/errors.png" alt="Errors page"></td>
    <td><img src="assets/screenshots/pending.png" alt="Pending requests"></td>
  </tr>
  <tr>
    <td><img src="assets/screenshots/new-share.png" alt="New share wizard"></td>
    <td><img src="assets/screenshots/folder-edit.png" alt="Folder editor"></td>
  </tr>
  <tr>
    <td><img src="assets/screenshots/instances.png" alt="Instances list"></td>
    <td><img src="assets/screenshots/overview-dark.png" alt="Overview in dark mode"></td>
  </tr>
</table>

## Quick start

You need Docker with the Compose plugin. Create a directory with these two files:

**`docker-compose.yml`**

```yaml
services:
  app:
    image: ghcr.io/macsatcom/syncthingmanager:latest
    network_mode: host
    env_file: .env
    environment:
      SM_DB_PATH: /data/manager.db
    volumes:
      - ./data:/data
    restart: unless-stopped
```

**`.env`**

```dotenv
SM_PASSWORD=choose-a-strong-password
TZ=Europe/Copenhagen
```

Then:

```sh
mkdir -p data && sudo chown 1000:1000 data   # the container runs as uid 1000
docker compose up -d
```

Open `http://<host>:8400`, sign in, and add your first instance under **Instances → Add instance**.

Alternatively, download `syncthingmanager-<version>.tar.gz` (or `.zip`) from the
[latest release](https://github.com/macsatcom/SyncthingManager/releases/latest). It contains a `docker-compose.yml`
pinned to that version, `.env.example` and this README: unpack it, `cp .env.example .env`, set `SM_PASSWORD` and run
`docker compose up -d`. For machines without access to ghcr.io, each release also has the image as a file
(`syncthingmanager-<version>-image-amd64.tar.gz` / `-arm64`); load it with `docker load -i <file>`.

To upgrade: `docker compose pull && docker compose up -d`. The database schema upgrades itself on start.
Pin a version (e.g. `:1.0.0`) instead of `:latest` if you prefer to upgrade deliberately.

> **Why host networking?** It lets the app reach Syncthing instances on `localhost`, including SSH tunnels on the
> Docker host. If all your instances are reachable over the network, you can use `ports: ["8400:8400"]` instead.

## Configuration

All settings are environment variables, usually set in `.env`. Only `SM_PASSWORD` is required; see
[`.env.example`](.env.example) for a commented template.

| Variable | Default | Description |
|---|---|---|
| `SM_PASSWORD` | – | Password for the web UI. The app refuses to start without it. |
| `SM_HOST` | `0.0.0.0` | Interface to listen on. Use `127.0.0.1` when only a local reverse proxy or tunnel should reach it. |
| `SM_PORT` | `8400` | Port to listen on. |
| `SM_DB_PATH` | `/data/manager.db` | SQLite database location inside the container. |
| `SM_SESSION_HOURS` | `168` | How long a login stays valid. |
| `SM_COOKIE_SECURE` | `0` | Set to `1` when users reach the UI over HTTPS. |
| `SM_FORWARDED_ALLOW_IPS` | `127.0.0.1` | Reverse proxies trusted for `X-Forwarded-*` (comma separated). See [Security](#security). |
| `SM_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR`. |
| `TZ` | `UTC` | Time zone for times shown in the UI, e.g. `Europe/Copenhagen`. |

## Adding an instance

**Instances → Add instance**, then fill in:

- **Name** – shown throughout the UI.
- **Base URL** – the Syncthing GUI address, e.g. `http://192.168.1.20:8384`.
- **API key** – from the Syncthing GUI under *Actions → Settings → General*.
- **Host header** – see below; `localhost` works for most setups.
- **Peer address** (optional) – what *other* instances should dial to reach this one, e.g. `tcp://nas.lan:22000`.
  Used by the new-share wizard instead of `dynamic`.
- **Base folder** (optional) – root directory the wizard suggests new folder paths under.

Press **Test connection** before saving.

### Remote instances, tunnels and the Host header

For an instance that isn't directly reachable, forward its GUI over SSH from the Docker host:

```sh
ssh -N -L 18384:localhost:8384 user@remote-host
```

and use `http://localhost:18384` as the base URL.

Syncthing rejects requests with an unknown `Host` header (`403 Host check error`). The app therefore always sends the
instance's **Host header** value (default `localhost`), whatever URL it connects to. If Syncthing is configured to only
accept its real hostname, enter that instead.

## Notifications

The **Notifications** page is the in-app feed. Add external channels under **Notifications → Channels**, then tick them
per notification type under **Notifications → Settings** (new channels start unticked). There you also set, per type,
how long a problem must last before it's reported, how often to remind, an hourly cap, and how long it must be gone
before a "resolved" message is sent.

**Telegram** – talk to @BotFather, send `/newbot` and copy the token. Send any message to your bot, then find your chat
id at `https://api.telegram.org/bot<TOKEN>/getUpdates` (`message.chat.id`) or via @userinfobot. Add a Telegram channel
with token and chat id, and press **Test**.

**Signal** – runs through a [signal-cli REST API](https://github.com/bbernhard/signal-cli-rest-api) container. Add it to
your `docker-compose.yml`:

```yaml
  signal-api:
    image: bbernhard/signal-cli-rest-api:0.102
    environment:
      MODE: native
    volumes:
      - ./data/signal:/home/.local/share/signal-cli
    ports:
      - "127.0.0.1:9922:8080"
    restart: unless-stopped
```

Start it, open `http://127.0.0.1:9922/v1/qrcodelink?device_name=syncthingmanager` and scan the code in the Signal app
(*Settings → Linked devices*). Add a Signal channel with API URL `http://127.0.0.1:9922`, your number as sender and one
recipient per line. Sending to your own number shows up as "Note to Self". Group recipients are `group.<id>`; ids that
contain `+` or `/` can't be used through Apprise.

**SMS** – via [sms-gateway-sim7600](https://github.com/macsatcom/sms-gateway-sim7600). Add an *SMS gateway* channel with
the gateway URL (use its restricted port, e.g. `http://host:8007`), an API key from the gateway's `API_KEYS`, and
recipients in international format (`+4512345678`), one per line. **Test** shows modem registration and signal
strength, then sends a test SMS to every recipient. Messages over 160 characters are split into several SMS.

**MQTT** – add an *MQTT* channel with the broker host and port (1883, or usually 8883 with *Use TLS*), an optional
username and password, a topic (default `syncthingmanager/notifications`) and QoS 0 or 1. Each notification is published
to that topic as JSON, without the retain flag:

```json
{"time": "2026-12-19T21:30:00+01:00", "type": "instance_unreachable", "severity": "error", "instance": "Office NAS",
 "folder": null, "title": "Office NAS: unreachable", "text": "connection refused", "resolved": false,
 "reminder": false, "duration_s": null}
```

`resolved` messages carry `duration_s`, how many seconds the problem lasted. **Test** connects and publishes a message
with `"type": "test"`.

**Kafka** – add a *Kafka* channel with the bootstrap servers (`host:port`, comma separated) and a topic (default
`syncthingmanager.notifications`). Each notification is sent as the same JSON as MQTT, keyed by the issue (e.g.
`instance_unreachable:1`) so all events about one problem land on the same partition, in order. Security options:

| Setting | Use for |
|---|---|
| None (`PLAINTEXT`) | A broker on your own network without login |
| TLS (`SSL`) | Encrypted, no login |
| SASL over TLS (`SASL_SSL`) | Confluent Cloud, Aiven, Redpanda Cloud, Amazon MSK with SCRAM, most hosted Kafka |
| SASL without TLS (`SASL_PLAINTEXT`) | Login on a trusted network |

SASL mechanisms: `PLAIN` (Confluent Cloud: API key as username, API secret as password), `SCRAM-SHA-256` and
`SCRAM-SHA-512` (Aiven, Amazon MSK). For brokers with a private CA (e.g. Aiven), paste the CA certificate in PEM form.
Amazon MSK's IAM login and Kerberos aren't supported. The topic must exist unless the broker creates topics
automatically. **Test** sends a message with `"type": "test"` and key `test`.

**Anything else** – add a *Custom* channel with any [Apprise URL](https://github.com/caronc/apprise/wiki).

## Instance stats

An instance's **Overview** tab shows CPU count, total RAM, hashing speed and platform, plus 24h and 7d graphs of
Syncthing's memory use, traffic in/out, data synced and data still to sync. The overview cards show a one-line summary.
Readings are taken every 5 minutes (the first about 30 seconds after start) and kept for 7 days; offline periods show as
gaps.

Syncthing doesn't report CPU usage, the machine's RAM in use, or free disk space. It only raises an "insufficient space"
folder error once free space drops below the folder's `minDiskFree` (default 1%), and then stops syncing that folder.
Raise `minDiskFree` in the folder's advanced settings to get that warning earlier.

## Backups

Everything the app knows lives in `data/manager.db`. To take a consistent copy while the app is running:

```sh
docker compose exec -T app python -m app.backup
```

This writes `data/backups/manager-YYYYmmdd-HHMMSS.db` (mode 0600) and keeps the newest 14. Run it nightly from the host's
crontab:

```cron
0 3 * * * cd /path/to/syncthingmanager && docker compose exec -T app python -m app.backup
```

Copy `data/backups` off the machine. If you use Signal, also back up `data/signal` (stop `signal-api` first).

**Restore:** stop the app, replace `data/manager.db` with a backup (delete any `manager.db-wal` and `manager.db-shm`
next to it), and start it again.

## Security

- The UI is protected by a single password (`SM_PASSWORD`). Sessions are signed cookies valid for `SM_SESSION_HOURS`;
  changing the password signs everyone out. Repeated wrong passwords from one address are throttled (5 per 5 minutes).
- Signing out removes the cookie from that browser. To revoke every session (e.g. after a leaked cookie), change
  `SM_PASSWORD`.
- Meant for a trusted LAN or behind a reverse proxy. Plain HTTP works; use an SSH tunnel or a TLS proxy if the network
  path isn't trusted, and set `SM_COOKIE_SECURE=1` when the proxy serves HTTPS.
- **Syncthing API keys are stored unencrypted** in `data/manager.db`. Anyone with that file controls every registered
  instance, so keep `data/` and its backups readable only by their owner.
- `/healthz` is public and returns only status and version, for health checks.

### Reverse proxy

The proxy **must preserve the `Host` header**: cross-site POSTs are blocked by comparing `Origin` with `Host`. Live
updates use server-sent events, so turn off response buffering. nginx example:

```nginx
location / {
    proxy_pass http://127.0.0.1:8400;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_buffering off;
    proxy_read_timeout 1h;
}
```

With the proxy on the same host, consider `SM_HOST=127.0.0.1`. `SM_FORWARDED_ALLOW_IPS` lists the proxies whose
`X-Forwarded-*` headers are trusted. If the proxy runs on another machine, add its IP; otherwise all users share one
login-throttle bucket. Don't use `*` unless the app port is reachable *only* through the proxy, since clients could then
fake their address and bypass the throttle.

## Development

Everything runs in Docker; no local Python needed. Clone the repository, then:

```sh
D="docker compose -f docker-compose.yml -f docker-compose.dev.yml"
$D up -d --build          # source mounted at /src, password "dev", http://localhost:8400
$D run --rm app pytest -q # test suite
```

The dev override mounts the source into the container, so code edits only need a restart, and installs the test
dependencies. Dependencies are pinned in `requirements.lock`; after changing `pyproject.toml`, regenerate it with
`pip freeze` from a clean install.

To run your own build in production instead of the published image:

```sh
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

### Releasing

1. Bump the version in `app/__init__.py` and `pyproject.toml`, and add a `## <version> – <date>` section to
   `CHANGELOG.md` (it becomes the release notes).
2. Commit, then tag and push: `git tag v1.2.0 && git push origin main v1.2.0`.

The [release workflow](.github/workflows/release.yml) checks the versions match, runs the tests, pushes the image to
`ghcr.io/macsatcom/syncthingmanager` (tags `1.2.0`, `1.2` and `latest`, for linux/amd64 and linux/arm64) and creates a
GitHub release with the compose bundle, the image files and `SHA256SUMS` as assets.

### Trying it against real Syncthing

[`docker-compose.test.yml`](docker-compose.test.yml) starts two throwaway Syncthing v2 instances:

```sh
docker compose -f docker-compose.test.yml up -d
```

Register them in the UI:

| | Base URL | API key | Peer address | Base folder |
|---|---|---|---|---|
| A | `http://localhost:18384` | `key-a` | `tcp://st-a:22000` | `/var/syncthing` |
| B | `http://localhost:28384` | `key-b` | `tcp://st-b:22000` | `/var/syncthing/other` |

Then try the new-share wizard. Tear down with `docker compose -f docker-compose.test.yml down -v`.

## License

[GNU Affero General Public License v3.0](LICENSE). You may use, modify and share this software; if you run a modified
version that others use over a network, you must offer them its source code.
