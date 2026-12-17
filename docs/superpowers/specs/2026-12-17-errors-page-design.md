# Errors page — Design (short)

## Intent
The stock Syncthing GUI shows errors/warnings per instance that the manager doesn't. Owner wants them all in one place. Live finding: "Auning Backup" had 4,828 failed items (insufficient disk space) invisible in the manager.

## Goals
- `/errors` page grouped by instance, two severities:
  - **Error**: instance unreachable/auth/hostcheck; system errors (`GET /rest/system/error`, "Clear" → `POST /rest/system/error/clear`); folder in error state (`/rest/db/status` `error` field / state `error`); failed items (`GET /rest/folder/errors?folder=`) grouped by normalised reason with count + up to 5 sample paths.
  - **Warning**: listener errors (`system/status.connectionServiceStatus[*].error`), discovery errors (`discoveryStatus[*].error`, shown as "x/y failing" + messages), restart required, pending devices/folders (count, link to /pending), GUI without password (`config.gui.user` empty).
- Nav badge (red errors / yellow warnings count) on every page; badge on overview instance cards.
- Live: FolderErrors / FolderSummary / ConfigSaved events refresh relevant data; system errors + system/status polled on each idle long-poll (~60 s) and on resync.
- Issues computed by a pure function so future notifications can reuse it.

## Non-goals
Notifications; per-file actions (override/revert); fixing errors from the UI (except clearing system errors).

## Approaches
1. Extend existing per-instance listener state + pure `collect_issues` — chosen (reuses event pipeline, one source of truth).
2. Fetch everything on page load — simpler but no live badge, slow with thousands of failed items.

## Decided
- Failed-item grouping key: error message with path-, folder- and number-specific parts stripped (e.g. "insufficient space … current 1.00 % < required 1 %" → "insufficient space in folder"). Store only counts + 5 samples per group in state (not thousands of entries); fetch with `perpage` large enough to count all.
- Discovery IPv6 "network is unreachable" counts as a warning like others (no special-casing).

## Left to the builder
Exact normalisation regexes, layout/styling consistent with existing pages.
