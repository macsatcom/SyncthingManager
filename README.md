# SyncthingManager (POC)

Central web UI for multiple Syncthing v2 instances.

    docker compose up -d --build   # UI on http://localhost:8400
    docker compose run --rm app pytest

Data lives in `./data/manager.db`.
