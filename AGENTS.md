# AGENTS.md
- Everything runs in Docker (no host Python). Tests: `docker compose run --rm app pytest` (pytest-asyncio auto mode, respx for HTTP mocks).
- Run: `docker compose up -d --build`; app on port 8400 (`SM_PORT`), DB `SM_DB_PATH` (`/data/manager.db`, volume `./data`).
- Compose uses `network_mode: host` so SSH tunnels/localhost Syncthing instances are reachable. `./` is mounted at `/src`, so code edits need no rebuild (restart for the server).
- Syncthing v2 only. Auth header `X-API-Key`. Use `/rest/config/...`; never deprecated `/rest/system/config`. PATCH replaces whole child arrays.
- Gotcha: Syncthing hostcheck rejects unknown Host headers with 403 "Host check error"; each instance has `host_header` (default `localhost`) sent as Host.
- Plans/specs: `docs/` and `.superpowers/sdd/2026-12-17-syncthing-manager-poc/` (brief, global-constraints).
