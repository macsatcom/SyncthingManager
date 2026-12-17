# SyncthingManager POC Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Dockerized central web UI giving an overview of multiple Syncthing v2 instances and letting you configure folders/devices/shares from one place.

**Architecture:** One FastAPI process proxies all Syncthing REST calls (browser never talks to Syncthing). Per-instance asyncio tasks long-poll `/rest/events`, update an in-memory state cache, and publish to an internal event bus; the browser gets live updates via SSE. Server-rendered Jinja + htmx; SQLite stores instances.

**Tech Stack:** Python 3.12, FastAPI, uvicorn, httpx, Jinja2, htmx (vendored), Cytoscape.js (vendored), SQLite (stdlib `sqlite3`), pytest, pytest-asyncio, respx. Docker + docker compose.

**Spec:** `docs/superpowers/specs/2026-12-17-syncthing-manager-poc-design.md`

## Global Constraints

- Everything runs in Docker; no host Python. Tests run via `docker compose run --rm app pytest`.
- `docker-compose.yml` uses `network_mode: host`; app listens on port `8400` (env `SM_PORT`).
- SQLite file at `/data/manager.db` (volume `./data:/data`, env `SM_DB_PATH`).
- Syncthing v2.x only. Auth header `X-API-Key`. Use `/rest/config/...` endpoints, never deprecated `/rest/system/config`.
- Per instance: `host_header` (default `localhost`), `verify_tls` (default false), optional `peer_address`, optional `base_folder`.
- Every config write: read current object → modify → show preview (before/after diff) → apply. PATCH replaces whole child arrays; never send partial arrays.
- Folder/device edit forms are per instance. Only the New share wizard spans instances.
- Wizard: device addresses = `["dynamic"]` unless instance has `peer_address`; never modify existing device entries; never assume shared paths across instances.
- No auth on the manager; API keys stored plaintext in SQLite.
- Notifications are NOT built; the event bus must allow extra subscribers later.

## Review Focus

1. Instance unreachable/tunnel down → pages still render, instance shown "down", listener retries with backoff (Task 3, Task 4).
2. Syncthing restarts → event `id` resets below our `since`; listener must detect and resync from 0 (Task 3).
3. Host-check rejection (HTTP 403 "Host check error") → surfaced as a clear per-instance error, not a crash (Task 2).
4. Wizard partial failure → later steps still reported, failed steps retryable, no rollback (Task 8).
5. Folder ID already exists on a target instance → wizard preview flags it and does not overwrite (Task 8).

---

## File Structure

```
Dockerfile, docker-compose.yml, pyproject.toml, README.md, AGENTS.md
app/main.py            FastAPI app factory, lifespan starts listeners
app/settings.py        env settings
app/db.py              SQLite instance store
app/st_client.py       Syncthing REST client
app/bus.py             in-process pub/sub
app/listener.py        per-instance event long-poll + state cache
app/state.py           InstanceState dataclasses
app/mesh.py            cross-instance aggregation (pure)
app/diff.py            dict before/after diff (pure)
app/wizard.py          share plan builder (pure) + executor
app/routes/{instances,overview,config_edit,pending,wizard,sse}.py
app/templates/*.html, app/static/{htmx.min.js,cytoscape.min.js,app.css}
tests/...              mirrors app/
```

### Task 1: Scaffold, Docker, instance store

**Files:** Create `Dockerfile`, `docker-compose.yml`, `pyproject.toml`, `app/main.py`, `app/settings.py`, `app/db.py`, `tests/test_db.py`, `tests/conftest.py`, `README.md`, `AGENTS.md`

**Interfaces:**
- Produces: `@dataclass Instance(id:int|None, name:str, base_url:str, api_key:str, host_header:str="localhost", verify_tls:bool=False, peer_address:str|None=None, base_folder:str|None=None)`; `class InstanceStore(path:str)` with `add(Instance)->Instance`, `get(id)->Instance|None`, `list()->list[Instance]`, `update(Instance)->None`, `delete(id)->None`; `create_app(settings)->FastAPI`.

- [ ] Step 1: Dockerfile (python:3.12-slim, install deps from pyproject incl. `[dev]` extra via build arg), compose service `app` with host network, `./data:/data`, `./:/src` mount for dev.
- [ ] Step 2: Write tests `test_add_and_list`, `test_update_roundtrip_all_fields`, `test_delete`, using tmp_path DB.
- [ ] Step 3: Run `docker compose run --rm app pytest tests/test_db.py -v` → FAIL.
- [ ] Step 4: Implement `InstanceStore` (create table on init) and `create_app` with `GET /healthz` → `{"ok": true}`.
- [ ] Step 5: Run tests → PASS; `docker compose up -d && curl localhost:8400/healthz` → `{"ok":true}`.
- [ ] Step 6: AGENTS.md: the docker test command, host-network note, Host-header gotcha. `git init` if needed; commit.

### Task 2: Syncthing client

**Files:** Create `app/st_client.py`, `tests/test_st_client.py`

**Interfaces:**
- Consumes: `Instance`.
- Produces: `class SyncthingError(Exception)` with `.status:int|None`, `.kind: Literal["unreachable","auth","hostcheck","http"]`; `class SyncthingClient(instance: Instance)` async methods: `get(path, **params)->Any`, `post(path, json=None, **params)`, `put(path, json)`, `patch(path, json)`, `delete(path, **params)`, `events(since:int, timeout:int=60)->list[dict]`, `aclose()`.

- [ ] Step 1: Tests with respx: `test_sends_api_key_and_host_header` (asserts `X-API-Key` and `Host: localhost`), `test_403_hostcheck_maps_kind` (body contains "Host check error" → kind `hostcheck`), `test_403_other_is_auth`, `test_connect_error_is_unreachable`, `test_events_passes_since_and_timeout`.
- [ ] Step 2: Run → FAIL.
- [ ] Step 3: Implement on `httpx.AsyncClient(base_url, verify=verify_tls, headers=..., timeout=10)`; `events` uses read timeout `timeout+10`.
- [ ] Step 4: Run → PASS. Commit.

### Task 3: Event bus, listener, state cache

**Files:** Create `app/bus.py`, `app/state.py`, `app/listener.py`; Modify `app/main.py` (lifespan starts one `InstanceListener` per instance, `app.state.listeners: dict[int, InstanceListener]`); Tests `tests/test_bus.py`, `tests/test_listener.py`

**Interfaces:**
- Produces: `class EventBus` with `subscribe()->asyncio.Queue`, `unsubscribe(q)`, `publish(msg: dict)` (msg = `{"instance_id", "type", "data"}`; slow subscribers drop oldest, never block). `@dataclass InstanceState(online:bool, error:str|None, my_id:str|None, version:str|None, uptime:int|None, config:dict|None, connections:dict, folder_status:dict[str,dict], pending_devices:dict, pending_folders:dict, restart_required:bool, last_event_id:int)`. `class InstanceListener(instance, bus)` with `start()`, `stop()`, `state: InstanceState`, `resync()->None` (fetches system/status, system/version, config, system/connections, db/status per folder, cluster/pending/*, config/restart-required).

- [ ] Step 1: Tests: `test_bus_fanout`, `test_bus_drops_oldest_when_full`; listener with fake client: `test_initial_resync_populates_state`, `test_event_id_reset_triggers_resync` (events returning id lower than `last_event_id` → resync called, since reset), `test_unreachable_sets_offline_and_retries` (backoff 1→2→4… max 30s, patched sleep), `test_relevant_events_trigger_partial_refresh` (`ConfigSaved`→config, `PendingDevicesChanged`→pending, `FolderSummary`→folder_status[folder]=data.summary, `DeviceConnected/Disconnected`→connections).
- [ ] Step 2: Run → FAIL. Step 3: implement. Step 4: Run → PASS. Every state change publishes to bus. Commit.

### Task 4: Instances UI

**Files:** Create `app/routes/instances.py`, `app/templates/{base,instances}.html`, `app/static/*`; Tests `tests/test_routes_instances.py`

- [ ] Step 1: Tests via TestClient with fake listeners: `test_add_instance_form_creates_and_starts_listener`, `test_list_shows_down_instance_with_error_kind`, `test_test_connection_endpoint` (`POST /instances/test` returns version or error kind).
- [ ] Step 2: FAIL → implement (list, add/edit/delete form incl. host_header/verify_tls/peer_address/base_folder, "test connection") → PASS. Commit.

### Task 5: Overview / mesh + live SSE

**Files:** Create `app/mesh.py`, `app/routes/{overview,sse}.py`, `app/templates/overview.html`; Tests `tests/test_mesh.py`, `tests/test_sse.py`

**Interfaces:**
- Produces: `build_mesh(states: dict[int, InstanceState], instances: list[Instance]) -> Mesh` where `Mesh = {"nodes": [{"device_id", "name", "managed": bool, "instance_id": int|None, "online": bool}], "edges": [{"a","b","connected": bool}], "folders": [{"folder_id","label","members":[{"device_id","instance_id"|None,"path"|None,"type"|None,"state"|None,"need_bytes"|None}]}]}`. `GET /events/stream` SSE emitting bus messages as `event: <type>`.

- [ ] Step 1: Tests: `test_managed_instances_dedup_by_device_id`, `test_unmanaged_device_appears_readonly` (device in config of a managed instance, not registered → `managed: False`), `test_folder_membership_merged_by_folder_id`, `test_edge_connected_from_connections`.
- [ ] Step 2: FAIL → implement → PASS.
- [ ] Step 3: Overview page: instance cards (health, version, uptime, restart-required badge + restart button → `POST /rest/system/restart`), Cytoscape mesh, folders × devices matrix with state; htmx re-fetches fragments on SSE events. Manual check against a real instance. Commit.

### Task 6: Per-instance folder/device editing

**Files:** Create `app/diff.py`, `app/routes/config_edit.py`, `app/templates/{folder_edit,device_edit,preview}.html`; Tests `tests/test_diff.py`, `tests/test_config_edit.py`

**Interfaces:**
- Produces: `diff(before: dict, after: dict) -> list[{"path": str, "before": Any, "after": Any}]` (dot paths, lists compared whole). Routes: `GET /i/{id}/folders/{fid}`, `POST .../preview`, `POST .../apply` (same for devices `/i/{id}/devices/{did}`).

- [ ] Step 1: Tests: `test_diff_nested_and_list_whole`, `test_form_groups_and_defaults_highlight` (fields differing from `/rest/config/defaults/folder` marked), `test_apply_puts_full_object` (asserts PUT body = fetched object with only edited fields changed, arrays intact), `test_ignores_saved_via_db_ignores`.
- [ ] Step 2: FAIL → implement. Groups: Basics (label, path, type, paused), Sharing (devices list with add/remove), Versioning (type, params, cleanupIntervalS), Ignores (`/rest/db/ignores`), Advanced (remaining scalar fields as raw inputs). Devices: name, addresses, compression, introducer, autoAcceptFolders, paused, rate limits. → PASS. Commit.

### Task 7: Pending inbox

**Files:** Create `app/routes/pending.py`, `app/templates/pending.html`; Tests `tests/test_pending.py`

- [ ] Step 1: Tests: `test_inbox_aggregates_all_instances`, `test_accept_device_posts_to_config_devices` (on originating instance only), `test_accept_folder_requires_path_and_posts_folder_shared_with_offerer`, `test_dismiss_calls_delete_pending`.
- [ ] Step 2: FAIL → implement. Accept folder pre-fills path from instance `base_folder` or defaults/folder path + label. → PASS. Commit.

### Task 8: New share wizard

**Files:** Create `app/wizard.py`, `app/routes/wizard.py`, `app/templates/wizard*.html`; Tests `tests/test_wizard.py`

**Interfaces:**
- Produces: `@dataclass Participant(instance_id:int|None, device_id:str, path:str|None, folder_type:str)` (instance_id None = unmanaged). `@dataclass Step(instance_id:int, action:Literal["add_device","add_folder"], payload:dict, status:Literal["pending","ok","failed","skipped"]="pending", error:str|None=None)`. `build_plan(folder_id, label, participants, states, instances, defaults: dict[int, dict]) -> tuple[list[Step], list[str]]` (steps, warnings). `async execute(plan: list[Step], clients) -> list[Step]` (runs all, continues after failure). `suggest_path(instance, defaults_folder: dict, label) -> str`.

- [ ] Step 1: Tests: `test_plan_adds_missing_devices_only` (existing device entries untouched), `test_device_address_dynamic_unless_peer_address`, `test_devices_steps_before_folder_steps`, `test_folder_shared_with_all_other_participants`, `test_unmanaged_participant_gets_no_steps`, `test_existing_folder_id_flagged_and_skipped`, `test_paths_are_per_instance_no_shared_assumption`, `test_suggest_path_prefers_base_folder_then_defaults`, `test_execute_continues_after_failure_and_marks_failed`, `test_retry_runs_only_failed_steps`.
- [ ] Step 2: FAIL → implement. Folder payload = instance's `/rest/config/defaults/folder` with id/label/path/type/devices set. → PASS.
- [ ] Step 3: UI: (1) id/label, (2) tick participants (managed + unmanaged devices from mesh), (3) per-instance path (prefilled via `suggest_path`, autocomplete via `/rest/system/browse?current=`) and type, (4) preview of all steps + warnings, (5) apply with per-step results and "Retry failed". Commit.

### Task 9: Verification

- [ ] Step 1: `docker compose run --rm app pytest -q` → all pass.
- [ ] Step 2: Optional `docker-compose.test.yml` with two `syncthing/syncthing` containers (fixed API keys via `STGUIAPIKEY`) — run wizard between them manually; confirm folder appears on both and connects.
- [ ] Step 3: Update README (run, add instance, tunnel/Host-header notes). Commit.
