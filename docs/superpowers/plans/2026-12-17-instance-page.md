# Instance Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Instance list expandable + `/i/{id}` tabbed page giving access to all per-instance settings incl. Syncthing's own settings.

**Architecture:** Server-rendered tabs on `/i/{id}`; settings forms reuse `app/routes/config_edit.py` preview/apply + fingerprint + diff helpers.

**Tech Stack:** existing.

**Spec:** `docs/superpowers/specs/2026-12-17-instance-page-design.md`

## Global Constraints
- Tests: `docker compose run --rm app pytest -q`; read `AGENTS.md`.
- Every Syncthing write: fresh GET → preview diff → apply with fingerprint check (mismatch/missing → no write, re-preview with "Configuration changed since preview — please review again") → full-object PUT.
- GUI `address`, `apiKey`, `useTLS`, LDAP: never written. Password blank → unchanged; password never rendered back.
- Untrusted Syncthing text autoescaped. IDs URL-encoded in links (`/` as `%2F`).

## Review Focus
1. Instance offline → `/i/{id}` tabs render with error notice, no 500.
2. GUI password field empty → no password change in diff; filled → included, never echoed in preview (mask).
3. Options list fields (listenAddresses, globalAnnounceServers) edited as one-per-line, untouched → no diff.
4. Editing own device name only changes `name` on `/rest/config/devices/{myID}`.
5. Defaults ignores round-trip preserves blank lines (same as folder ignores).

---

### Task 1: Instance list expand + tabbed instance page

**Files:** Modify `app/routes/instances.py`, `app/templates/instances.html`, `app/routes/config_edit.py` (instance_detail), `app/templates/instance_detail.html`; Tests `tests/test_instance_page.py`

- [ ] Tests: `test_instances_list_links_and_expands_folders` (name link `/i/{id}`, folder label + edit link inside `<details>`, failed count), `test_detail_overview_tab_counts_and_restart`, `test_detail_folders_tab_columns`, `test_detail_devices_tab_marks_self_and_connected`, `test_detail_connection_tab_embeds_instance_form` (posts to existing `/instances/{id}/edit`), `test_detail_offline_renders_notice`.
- [ ] RED → implement → GREEN + full suite → commit.

### Task 2: Syncthing settings tab

**Files:** Create `app/routes/settings_edit.py`, `app/templates/settings_*.html`; Modify `app/main.py` (router), `instance_detail.html` (tab content/link); Tests `tests/test_settings_edit.py`

**Interfaces:** Routes `GET /i/{iid}/settings/{section}` where section ∈ `general|connections|bandwidth|gui|defaults-folder|defaults-device|defaults-ignores|advanced`; `POST .../preview`, `POST .../apply`. Endpoints: options `/rest/config/options`, gui `/rest/config/gui`, own device `/rest/config/devices/{myID}`, `/rest/config/defaults/folder|device|ignores`. Defaults folder/device forms may reuse folder/device form builders from `config_edit.py`.

- [ ] Tests: one preview+apply test per section asserting PUT body = fetched object with only edited field changed; `test_gui_readonly_fields_never_written`, `test_gui_password_blank_unchanged_and_masked`, `test_list_fields_untouched_no_diff`, `test_fingerprint_mismatch_no_write`, `test_defaults_ignores_blank_lines_preserved`, `test_offline_instance_error_not_500`.
- [ ] RED → implement → GREEN + full suite → AGENTS.md line if a gotcha → commit.
