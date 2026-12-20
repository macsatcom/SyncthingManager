# Changelog

## 1.2.0 – 2026-12-20

- New MQTT notification channel: publishes each notification as JSON to a topic (optional TLS, username/password, QoS 0/1).
- New Kafka notification channel: JSON per notification keyed by issue; PLAINTEXT, TLS and SASL (PLAIN, SCRAM-SHA-256/512) with optional custom CA.

## 1.1.0 – 2026-12-19

- Redesigned UI: new look in light and dark mode, sidebar with icons, app logo and favicon, Syncthing logo in the mesh graph.
- Resolved notifications show how long the problem lasted (feed and channel messages).
- `docker-compose.yml` now pulls the published image `ghcr.io/macsatcom/syncthingmanager`; build from source with
  `-f docker-compose.build.yml`.
- README rewritten with screenshots.
- Licensed under AGPL-3.0.
- Published as a container image (linux/amd64 and linux/arm64) with GitHub releases.

## 1.0.0 – 2026-12-18

First production release (previously a POC).

- Password-protected UI (`SM_PASSWORD`), signed session cookies, login throttling, sign-out.
- Versioned database schema; existing POC databases are upgraded automatically.
- Production container: non-root (uid 1000), no dev dependencies, healthcheck, `restart: unless-stopped`, settings via `.env`, pinned dependencies (`requirements.lock`).
- Configurable listen address, log level and trusted proxies.
- Online database backups with rotation (`python -m app.backup`).
- Version shown in the UI and in `/healthz`.

### Upgrading from the POC

1. `cp .env.example .env` and set `SM_PASSWORD`.
2. `sudo chown -R 1000:1000 data` (the POC container ran as root).
3. `docker compose up -d --build`.
4. For development, use `docker compose -f docker-compose.yml -f docker-compose.dev.yml ...` (source mount, test deps, password `dev`).
