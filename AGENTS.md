# AGENTS.md
- Everything runs in Docker (no host Python). Tests: `docker compose run --rm app pytest` (pytest-asyncio auto mode, respx for HTTP mocks).
- Run: `docker compose up -d --build`; app on port 8400 (`SM_PORT`), DB `SM_DB_PATH` (`/data/manager.db`, volume `./data`).
- Compose uses `network_mode: host` so SSH tunnels/localhost Syncthing instances are reachable. `./` is mounted at `/src`, so code edits need no rebuild (restart for the server).
- Syncthing v2 only. Auth header `X-API-Key`. Use `/rest/config/...`; never deprecated `/rest/system/config`. PATCH replaces whole child arrays.
- Gotcha: Syncthing hostcheck rejects unknown Host headers with 403 "Host check error"; each instance has `host_header` (default `localhost`) sent as Host.
- Plans/specs: `docs/` and `.superpowers/sdd/2026-12-17-syncthing-manager-poc/` (brief, global-constraints).
- Integration: `docker-compose.test.yml` = two real syncthing:2 (st-a :18384 key-a, st-b :28384 key-b); peers use `tcp://st-a:22000` over the compose network. Host header `localhost` passes hostcheck via port mapping.
- Gotcha (verified live): Syncthing allows folder IDs with "/", but `GET /rest/config/folders/a%2Fb` (and raw `a/b`) returns 404 even when it exists, so 404 ≠ absent. We reject "/" in IDs for wizard and pending-accept.
