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
