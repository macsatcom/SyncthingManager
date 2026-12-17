# Apprise Channels Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Telegram/Signal/custom Apprise channels with UI, routing columns, test button, and resolved hold-down.

**Architecture:** Channels table in SQLite → runner builds `Dispatcher` channels each tick from store (`ui` + `ch:<id>` AppriseChannel). Engine gains resolve hold-down. Routing matrix columns are dynamic.

**Tech Stack:** existing + `apprise~=2.4`.

**Spec:** `docs/superpowers/specs/2026-12-17-apprise-channels-design.md`

## Global Constraints
- Tests: `docker compose run --rm app pytest -q` (rebuild image after adding dependency: `docker compose build`). Read `AGENTS.md`.
- Never call real network services in tests: mock `apprise.Apprise` (monkeypatch) .
- Secrets never fully rendered back in HTML; never logged.
- `evaluate` stays pure.

## Review Focus
1. Channel send hangs → engine tick still completes (timeout), other channels delivered.
2. Issue flaps clear→back within hold-down → no resolved, no new appear.
3. Deleting a channel → its routing removed; past feed rows still render.
4. Editing a channel without re-entering the token keeps the old token.
5. Signal URL built correctly for http vs https and multiple recipients.

---

### Task 1: Backend — engine hold-down, channel store, AppriseChannel, dynamic dispatch

**Files:** Modify `pyproject.toml`, `app/notify/types.py`, `app/notify/engine.py`, `app/notify/store.py`, `app/notify/channels.py`, `app/notify/runner.py`; Tests `tests/test_notify_engine.py`, `tests/test_notify_channels.py`

**Interfaces:**
- `Settings.resolve_after_s: dict[str,int]` (default 300 all types). Engine: on clear, keep state with `cleared_at`; send resolved when `now - cleared_at >= resolve_after_s`; reappear within → clear `cleared_at`, no notification. Unsent issues still dropped immediately on clear.
- `@dataclass ChannelDef(id: int|None, name: str, kind: Literal["telegram","signal","apprise"], url: str, enabled: bool=True)`; store: `list_channels()`, `get_channel(id)`, `add_channel(ChannelDef)->ChannelDef`, `update_channel(ChannelDef)`, `delete_channel(id)` (also removes `ch:<id>` from settings.enabled).
- `telegram_url(token, chat_id) -> str`; `signal_url(api: str, from_no: str, to: list[str]) -> str` (api like `http://host:9922` → `signal://host:9922/...`, https → `signals://`); `mask_url(url) -> str`.
- `AppriseChannel(name, url, timeout=15)` with `async send(n)` (raise on failure) and `async test() -> tuple[bool, str]`. Format per spec.
- Runner builds `{"ui": UIChannel, **{f"ch:{c.id}": AppriseChannel(...) for enabled c}}` each tick; `CHANNELS` no longer static — `channel_keys(store) -> list[str]`.

- [ ] Tests: `test_resolve_holddown_sends_after_5min`, `test_flap_within_holddown_no_resolved_no_appear`, `test_unsent_issue_clear_still_dropped`, `test_telegram_url`, `test_signal_url_http_https_multi`, `test_mask_url_hides_secrets`, `test_apprise_channel_send_formats_title_body_type` (mock Apprise), `test_apprise_channel_failure_raises`, `test_apprise_channel_timeout` (slow mock → raises within timeout), `test_store_channels_crud_and_delete_cleans_routing`, `test_runner_dispatches_to_enabled_apprise_channels`.
- [ ] RED → implement → GREEN + full suite → commit.

### Task 2: UI — channels page, test button, dynamic matrix, compose, README

**Files:** Create `app/templates/notification_channels.html`, `app/templates/notification_channel_form.html`; Modify `app/routes/notifications.py`, `app/templates/notification_settings.html`, `app/templates/notifications.html` (channel names in feed), `docker-compose.yml`, `README.md`, `AGENTS.md`; Tests `tests/test_notify_routes.py`

- [ ] Routes: `GET /notifications/channels`, `GET/POST /notifications/channels/new?kind=`, `GET/POST /notifications/channels/{id}/edit` (blank secret fields keep old values), `POST /notifications/channels/{id}/delete`, `POST /notifications/channels/{id}/toggle`, `POST /notifications/channels/{id}/test` (htmx fragment ok/error). Kind forms: Telegram (token, chat id), Signal (API URL, from, to one per line), Custom (Apprise URL). Validation 422.
- [ ] Settings matrix: columns = `ui` + each channel (name), new channels unticked; add "Resolve after (min)" per type. Feed shows channel names (fallback "deleted channel").
- [ ] Compose: `signal-api` service under `profiles: [signal]`. README: Telegram + Signal setup steps. AGENTS.md compact line(s).
- [ ] Tests: `test_channels_crud_pages`, `test_edit_blank_token_keeps_old`, `test_test_button_success_and_failure` (mock), `test_matrix_has_channel_columns_unticked`, `test_secrets_not_rendered`, `test_resolve_after_setting_saved`.
- [ ] RED → implement → GREEN + full suite → commit.
