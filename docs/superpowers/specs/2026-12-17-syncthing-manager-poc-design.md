# SyncthingManager POC — Design

## Intent
Owner runs several Syncthing instances and finds configuring them (especially across instances) painful. Goal: one central web UI that gives an **overview of the whole setup** and lets you **configure shares, folders and devices from one place**, using the Syncthing REST API (docs.syncthing.net/dev/rest.html, written for v2.1).

## Goals (POC)
- Register multiple Syncthing instances (name, base URL, API key).
- Overview: per-instance health (up/down, version, device ID, uptime), and a mesh view of devices × folders × connection state across all instances.
- Live status via `/rest/events` long-poll per instance (connections, folder state/completion, errors, pending devices/folders, restart-required).
- Central configuration:
  - **New share wizard**: choose folder ID/label, tick participating instances, per-instance path + folder type; the tool makes all devices know each other (`/rest/config/devices`) and creates the folder on each (`/rest/config/folders`), sharing it with the other participants.
  - Edit existing folders/devices via grouped forms (Basics, Sharing, Versioning, Ignores via `/rest/db/ignores`, Advanced), highlighting values differing from `/rest/config/defaults/*`.
  - Unified inbox of pending devices/folders (`/rest/cluster/pending/*`) with accept/dismiss.
  - Show restart-required badge and offer restart (`/rest/system/restart`).

## Non-goals (POC)
- Notifications (designed for, not built — see Future).
- Auth/multi-user on the manager itself (runs on trusted LAN).
- Options/GUI/LDAP editing beyond read-only display, file browsing, versions restore, upgrades.

## Anti-goals
- Must not silently break a working setup: every write shows what will change on which instance before applying; PATCH semantics replace child arrays entirely, so always read-modify-write full child objects.
- Must not become a slower, worse clone of the stock Syncthing GUI per instance — the value is the cross-instance view.

## Constraints
- Runs in **Docker**; all Python deps live in the image. Nothing assumed installed on host beyond Docker.
- Instances not on the LAN are reached through tunnels the owner sets up; the manager only ever connects to `local IP:port`.
- Syncthing doesn't send CORS headers → browser never talks to Syncthing directly; the backend proxies and holds API keys.
- **Host-check gotcha**: Syncthing rejects requests whose `Host` header isn't localhost when its GUI listens on 127.0.0.1 (typical behind SSH tunnels). The client must send `Host: localhost` (configurable per instance), or the instance must set `insecureSkipHostcheck`.
- HTTPS GUIs often have self-signed certs → per-instance "verify TLS" toggle.
- Container must reach host-local tunnel ports: use `network_mode: host` (Linux) by default.

## Approaches considered
1. **Python FastAPI (async) + htmx + Jinja templates** — chosen. Fast iteration, no frontend build, long-running async event listeners fit naturally, and Apprise (Python) makes future notifications nearly free.
2. Node/TS + React — richer UI, but more tooling than a POC needs.
3. Single Go binary — great deployment, slower to iterate during exploration.

## Decided how
- Backend: FastAPI + httpx (async). One background task per instance long-polls `/rest/events` (track `since` id; on gap/restart, resync full state) and keeps an in-memory state cache.
- Frontend: server-rendered Jinja + htmx; live updates via SSE from backend to browser. Mesh view with a small JS graph lib (e.g. Cytoscape.js or vis-network, vendored, no build step).
- Persistence: SQLite (instances, later notification rules) in a mounted volume. API keys stored there (POC: plaintext, file in volume).
- Packaging: Dockerfile + docker-compose.yml, single container.
- Event pipeline built as an internal pub/sub bus so notifications can later subscribe without rework.

## Future: notifications (design-for, not build)
Rules = event type + filter (instance/folder/device) + debounce/duration ("disconnected > 10 min", "out of sync > X h", folder errors, new pending device/folder) → channel. Channels via **Apprise** URLs (Telegram, Signal via signal-cli REST, ntfy, email, …) plus custom adapters if needed. Rate-limiting/grouping required — Syncthing events are chatty.

## Clarifications
Decided by owner:
- **Editing is per instance**: folder/device forms edit one instance's config; overview is used to navigate. Only the New share wizard spans instances.
- **Peer addresses**: when the wizard introduces instances to each other, device address = `dynamic` (discovery/relays). Instance registration has an optional "peer address" field that, if set, is used instead. Existing device entries are left untouched.
- **Folder paths differ per instance** (local standards): the wizard never assumes a shared path or layout. Each instance's path is entered on its own, pre-filled from that instance's `/rest/config/defaults/folder` path (+ folder label), with autocomplete via that instance's `/rest/system/browse`. Optionally a per-instance "base folder" saved at registration overrides the prefill.
- **Versions**: all instances run Syncthing v2.x; target v2 only. Show version per instance; no v1 compatibility work.

Builder's calls (owner may override):
- **Wizard failure handling**: show a full preview of every change on every instance first; apply in order (devices before folders), report per-step success/failure, and offer retry for failed steps. No automatic rollback in the POC.
- **Unmanaged devices** (phones, unreachable peers): shown in the mesh as read-only nodes, based on what the managed instances report. The wizard can add them as share targets on the managed side only.
- **Inbox accept** applies to the single instance it came from (simple single-instance call).

## Left to the builder
Exact page layout and styling, graph library choice, module layout, test approach (mock Syncthing API with recorded fixtures; optional integration test against `syncthing/syncthing` containers in compose).
