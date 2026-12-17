# SyncthingManager (POC)

Central web UI for managing multiple Syncthing v2 instances (overview/mesh, folder & device edit, pending inbox, new-share wizard).

## Run

    docker compose up -d --build   # UI on http://localhost:8400 (SM_PORT)
    docker compose run --rm app pytest -q

Data lives in `./data/manager.db` (`SM_DB_PATH`). The compose file uses `network_mode: host`, so `localhost` ports
(including SSH tunnels) are reachable from the app. `./` is mounted at `/src`: code edits need only a restart.

## Security

The manager has **no authentication** and stores/uses each instance's Syncthing API key. Anyone who can reach its port can
manage (and read the config of) every registered instance. It binds to `0.0.0.0` by default: restrict it with a firewall
or by binding to localhost/a trusted interface, and only run it on a trusted LAN. A basic CSRF guard rejects cross-site
POSTs, but it is not a substitute for access control.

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
