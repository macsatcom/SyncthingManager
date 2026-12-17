# Errors Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Show all Syncthing errors/warnings from every instance in one `/errors` page with live badges.

**Architecture:** Listener fetches extra error data into `InstanceState`; pure `collect_issues()` turns state into `Issue` list; routes/templates render it; SSE refreshes.

**Tech Stack:** existing (FastAPI, httpx, Jinja2, htmx, pytest/respx in Docker).

**Spec:** `docs/superpowers/specs/2026-12-17-errors-page-design.md`

## Global Constraints
- Tests: `docker compose run --rm app pytest -q`. Read `AGENTS.md`.
- Never store thousands of failed items in state: counts + max 5 sample paths per group.
- Pure issue computation (no I/O) in `app/issues.py`.
- Error messages from Syncthing are untrusted text → autoescaped templates only.

## Review Focus
1. Instance offline → only one "unreachable" error for it, no stale folder errors shown as current (mark stale or hide).
2. `/rest/folder/errors` returns `errors: null` → treated as none.
3. Folder removed from config → its failed-item entries dropped.
4. Clear system errors on an instance that's down → error message, no 500.
5. Huge failed-item counts (≥5000) → page renders fast (grouped).

---

### Task 1: Error data + issue model

**Files:** Modify `app/state.py`, `app/listener.py`; Create `app/issues.py`; Tests `tests/test_issues.py`, `tests/test_listener.py`

**Interfaces:**
- Produces: `InstanceState` new fields `system_errors: list[dict]` (`{"when","message"}`), `failed_items: dict[str, list[FailedGroup]]` (folder_id → groups), `listener_errors: dict[str,str]`, `discovery_errors: dict[str,str]`, `discovery_total: int`, `gui_no_password: bool`.
- `@dataclass FailedGroup(reason: str, count: int, samples: list[str])`; `group_failed_items(errors: list[dict]) -> list[FailedGroup]` (sorted by count desc); `normalise_reason(msg: str) -> str`.
- `@dataclass Issue(instance_id: int, instance_name: str, severity: Literal["error","warning"], kind: str, title: str, detail: str|None=None, folder_id: str|None=None, count: int|None=None, samples: list[str]=[], link: str|None=None)`; `collect_issues(instances: list[Instance], states: dict[int, InstanceState]) -> list[Issue]`; `count_issues(issues) -> tuple[int,int]` (errors, warnings).
- Listener: `refresh_errors()` fetches `/rest/system/error`, `/rest/system/status` (listener/discovery), `/rest/folder/errors?folder=&perpage=100000` per folder; called in `resync()`, on each empty poll (alongside existing uptime check), and on `FolderErrors` events (that folder only). `gui_no_password` from config `gui.user` empty.

- [ ] Step 1: Tests: `test_normalise_reason_strips_paths_and_numbers` (both real samples below → same reason "syncing: insufficient space in folder"), `test_group_failed_items_counts_and_5_samples`, `test_null_errors_is_empty`, `test_offline_instance_only_unreachable_issue`, `test_issue_kinds_and_severities` (system error→error, folder state error→error, failed items→error with count, listener/discovery→warning, restart_required→warning, pending→warning link /pending, gui_no_password→warning), `test_removed_folder_failed_items_dropped`, listener: `test_resync_fetches_error_data`, `test_folder_errors_event_refreshes_that_folder`.
  Real samples: `syncing: insufficient space in folder "Audio" (rfntn-rrsto) (/backup/Audio): current 1.00 % < required 1 %` and `syncing: insufficient space in folder "VPS Docker Backup" (2ugcv-rsskg) (/backup/vps-docker-backup): current 0.99 % < required 1 %`.
- [ ] Step 2: RED. Step 3: implement. Step 4: GREEN + full suite. Step 5: commit.

### Task 2: Errors page, badges, clear

**Files:** Create `app/routes/errors.py`, `app/templates/errors.html`; Modify `app/main.py` (router), `app/templates/base.html` (nav "Errors" + badge), overview card template (badge), `app/templates/overview.html` or base SSE script (refresh badge/fragment); Tests `tests/test_errors_routes.py`

**Interfaces:** Consumes Task 1 `collect_issues`, `count_issues`. Routes: `GET /errors` (page), `GET /errors/fragment` (list for htmx refresh), `GET /errors/badge` (nav badge fragment), `POST /instances/{id}/errors/clear` → `POST /rest/system/error/clear`, then clear state.system_errors, redirect/fragment.

- [ ] Step 1: Tests: `test_errors_page_groups_by_instance_and_severity`, `test_failed_items_render_reason_count_samples` (no per-file flood: 5000 errors → ≤5 sample paths rendered), `test_nav_badge_counts`, `test_clear_system_errors_calls_api_and_clears_state`, `test_clear_when_down_shows_error_not_500`, `test_untrusted_message_escaped` (`<script>` in message).
- [ ] Step 2: RED. Step 3: implement; SSE (existing EventSource) also refreshes `/errors/badge` and, on /errors, the fragment. Step 4: GREEN + full suite. Step 5: AGENTS.md line if a gotcha emerged; commit.
