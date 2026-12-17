# Notification Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Central notification engine (issue-diff), routing matrix, settings GUI and UI-feed channel.

**Architecture:** Pure `evaluate()` diffs current issues against persisted state and settings → list of `Notification`s; a background task runs it every 30 s / on bus `state` (debounced 5 s) and hands results to a dispatcher that calls enabled channels' `send()`. UI channel stores to SQLite.

**Tech Stack:** existing (FastAPI, SQLite stdlib, Jinja2/htmx, pytest in Docker).

**Spec:** `docs/superpowers/specs/2026-12-17-notifications-design.md` (incl. "Builder's calls" — binding)

## Global Constraints
- Tests: `docker compose run --rm app pytest -q`; read `AGENTS.md`.
- Types and defaults exactly as the spec table (+ `security_warning`, `suppressed`).
- Never one message per file; counts never part of issue keys.
- Engine logic pure and clock-injected (`now: float` param); no I/O in `app/notify/engine.py`.
- Untrusted Syncthing text autoescaped in templates.

## Review Focus
1. Manager restart with persisted state → zero notifications if nothing changed.
2. First ever run (empty state) → seeds silently.
3. Instance goes down → only `instance_unreachable` (after 15 min); no resolved storm for its folders.
4. 812 permission-denied failures in one folder → exactly one notification.
5. Channel `send()` raising → logged, other channels still delivered, engine keeps running.

---

### Task 1: Engine core (pure)

**Files:** Create `app/notify/__init__.py`, `app/notify/types.py`, `app/notify/engine.py`; Tests `tests/test_notify_engine.py`

**Interfaces (produces):**
- `types.py`: `TYPES: dict[str, TypeDef]` with `TypeDef(key, label, severity, default_delay_s, default_reminder_s, default_channels: set[str])`; `@dataclass Settings(enabled: dict[str, set[str]] (type→channels), delay_s: dict[str,int], reminder_s: dict[str,int], hourly_cap: dict[str,int], retention_days: int=30)`; `default_settings() -> Settings`; `CHANNELS = ["ui"]` (list, extended later).
- `@dataclass NIssue(key, type, severity, instance_id, instance_name, folder_id: str|None, folder_label: str|None, title, text)`.
- `current_issues(instances, states) -> dict[str, NIssue]` — built from `app.issues.collect_issues` plus state (failed items per folder+reason, per pending request, per listener address, per discovery server); instance down → only its `instance_unreachable` entry plus marker set `down_instances`. Returns `(issues, down_instances: set[int])`.
- `@dataclass IssueState(key, type, instance_id, first_seen: float, sent_channels: list[str], notified_at: float|None, last_reminder: float|None, snapshot: dict)` (snapshot = NIssue fields for resolved text).
- `@dataclass Notification(time, type, severity, instance_id, instance_name, folder_id, folder_label, key, title, text, resolved: bool, reminder: bool, channels: list[str])`.
- `evaluate(now, issues, down_instances, state: dict[str, IssueState], settings, sent_log: list[tuple[float,str]], seeded: bool) -> tuple[list[Notification], dict[str, IssueState], list[tuple[float,str]]]` implementing all spec rules (delay, flapping reset, reminder, resolved-only-if-sent to same channels, rolling-hour cap on appear+reminder per type with one `suppressed` summary per type per window, frozen issues of down instances, seeding when `seeded=False` returns no notifications and marks all current issues as already-notified with channels = currently enabled).

- [ ] Tests (each with explicit `now` values): `test_seed_first_run_silent`, `test_restart_no_change_silent`, `test_delay_then_send`, `test_clear_before_delay_sends_nothing_and_resets`, `test_resolved_only_if_sent_same_channels`, `test_reminder_interval`, `test_cap_rolling_hour_and_single_summary`, `test_suppressed_resent_when_window_frees`, `test_instance_down_freezes_others_then_resolves_on_return`, `test_unreachable_default_delay_900s`, `test_failed_items_one_per_folder_reason_counts_ignored` (812 → 1, then count 900 → nothing), `test_pending_per_request`, `test_discovery_off_by_default`, `test_disabled_type_tracked_enable_later_no_backfill`, `test_settings_change_applies_next_tick`.
- [ ] RED → implement → GREEN + full suite → commit.

### Task 2: Persistence, dispatcher, UI channel, background task

**Files:** Create `app/notify/store.py`, `app/notify/channels.py`, `app/notify/runner.py`; Modify `app/main.py` (lifespan start/stop runner; `app.state.notify`); Tests `tests/test_notify_runtime.py`

**Interfaces:** `NotifyStore(path)`: `load_state()/save_state(dict)`, `load_settings()->Settings` (defaults merged), `save_settings(Settings)`, `add_notification(Notification)->int`, `list_notifications(limit=200, offset=0)`, `prune(older_than: float)`, `sent_log` persistence, `seeded` flag. `class Channel(Protocol): name: str; async send(n: Notification) -> None`. `UIChannel(store)`. `Dispatcher(channels: dict[str, Channel])` → `async dispatch(notifs) -> None` (per-channel try/except + log; record delivered channels on the stored UI row). `NotifyRunner(app, store, dispatcher, interval=30, debounce=5, clock=time.time)` with `start()/stop()/tick()`; subscribes to bus for `state`. Instance deletion: drop that instance's state keys on next tick (instances no longer in store).

- [ ] Tests: `test_store_roundtrip_state_settings_notifications`, `test_prune_retention`, `test_dispatcher_channel_error_isolated`, `test_runner_tick_persists_and_dispatches`, `test_runner_restart_silent` (two runner instances over same DB), `test_deleted_instance_state_dropped`.
- [ ] RED → implement → GREEN + full suite → commit.

### Task 3: Feed + settings UI

**Files:** Create `app/routes/notifications.py`, `app/templates/notifications.html`, `app/templates/notification_settings.html`; Modify `app/main.py` (router), `app/templates/base.html` (nav "Notifications"); Tests `tests/test_notify_routes.py`

- [ ] Routes: `GET /notifications` (feed, newest first, pagination 100/page; time, instance, type label, severity, title, text, resolved/reminder badges, channels); `GET /notifications/settings` (matrix types×channels checkboxes + per-type delay min, reminder h (0=off), hourly cap; retention days; defaults shown as hints); `POST /notifications/settings` (validate ints ≥0, save, flash). Feed auto-refreshes via existing SSE refresh trigger (`hx-trigger="refresh from:body"` on list fragment `GET /notifications/fragment`).
- [ ] Tests: `test_feed_lists_newest_first_and_escapes`, `test_settings_form_shows_defaults`, `test_settings_save_and_validate`, `test_nav_has_notifications`.
- [ ] RED → implement → GREEN + full suite → AGENTS.md lines (engine location, silent seeding) → commit.
