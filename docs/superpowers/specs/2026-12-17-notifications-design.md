# Notification engine + UI feed — Design

## Intent
A central notification engine in the manager that decides *when* something is worth telling the owner and routes it to channels. The UI is not a daily monitoring tool: the UI feed is a simple history of what was sent. Real value comes later from external channels (Telegram, Signal via Apprise, a central log server). This phase builds the engine, the routing matrix, settings GUI and the UI feed channel; channel interface ready for later channels.

## Goals
- Notification types (built-in), each = an issue appearing / clearing:

| Type key | Trigger | Default enabled (UI feed) | Default delay | Reminder |
|---|---|---|---|---|
| `instance_unreachable` | instance down / back online | on | 15 min | 24 h |
| `folder_failed_items` | per folder **per reason** group appears / clears | on | 0 | 24 h |
| `folder_error` | folder state error / resolved | on | 0 | 24 h |
| `system_error` | system error message appears (resolved when gone/cleared) | on | 0 | off |
| `pending_request` | new pending device/folder (resolved when accepted/dismissed) | on | 0 | off |
| `restart_required` | restart required / done | off | 0 | off |
| `discovery_listener` | discovery or listener error / resolved | off | 0 | off |
| `security_warning` | Syncthing GUI without password | off | 0 | off |

- Per type settings (GUI): delay ("must last N minutes" before first notify; resolved only sent if the appear was sent), reminder interval (0 = off; reminder re-sends while still active), hourly cap (default 10 per type across instances; excess collapsed into one "N more suppressed" summary per hour).
- Routing matrix: types × channels on/off (GUI). Channels in this phase: `ui` only; interface for more.
- Notification payload (structured, channel-agnostic): `id, time, type, severity (error|warning|info), instance_id, instance_name, folder_id?, folder_label?, key (stable issue key), title, text, resolved: bool, reminder: bool`.
- UI feed page `/notifications`: newest first, time, instance, type, severity, title/text, resolved badge, channels delivered to. Retain 30 days (configurable). No read/unread.
- Settings page `/notifications/settings`: matrix + per-type delay/reminder/cap + retention.
- Silent startup: engine state (active issue keys, first_seen, notified_at, last_reminder) persisted in SQLite; after restart only real changes are reported. First run ever (no state): seed state from current issues without notifying.

## Non-goals
External channels (Telegram/Signal/Apprise/log server) — next phase. User-written rules on raw events. Read/unread, acknowledge.

## Anti-goals
- Flooding: never one message per file; failed items grouped per folder+reason; count changes never notify.
- Re-sending old state on every restart.

## Approach (chosen: A, issue-diff engine)
Background task every 30 s and on bus `state` (debounced ≥5 s): build current issue set via `collect_issues()` extended to one entry per folder+reason → diff against persisted engine state → apply delay/reminder/cap → dispatcher → enabled channels' `async send(notification)`. UI channel writes to `notifications` table.
Rejected: B event-driven rules (duplicates issue logic, timers hard to persist, noisy raw events); C external tool (rules outside the manager).

## Decided details
- Issue key: `type:instance_id[:folder_id][:reason or sub-key]` — stable across polls.
- Instance unreachable suppresses that instance's other issue appear/clear transitions while down (no "resolved" storm when it goes offline; state frozen).
- Removing an instance from the manager: drop its engine state silently.
- Settings stored in SQLite (single JSON row or table); defaults from code; GUI shows defaults.
- Nav item "Notifications".

## Builder's calls (owner may override)
- **Pending**: one issue per request (key `pending_request:iid:device:<id>` / `pending_request:iid:folder:<fid>:<offerer>`), so every new request notifies once; `collect_issues` gets per-request entries (count-issue in errors page may stay).
- **GUI without password** (`gui_no_password`): own type `security_warning`, default off on all channels, delay 0, no reminder.
- **Delay & flapping**: an issue that clears before its delay elapses sends nothing and its state is dropped; if it reappears, the delay starts over (first_seen resets).
- **Resolved** is sent only if the appear was sent, to the same channels the appear went to.
- **Hourly cap**: rolling 60 min, per type, counts appear + reminder notifications (resolved never capped). Suppressed appears are not marked as sent (so no resolved later, but they stay eligible: they're re-evaluated next tick once the window frees up). One summary per type per window: type `suppressed`, severity `info`, "N more <type> notifications suppressed", routed like the type it summarises.
- **Instance down**: `instance_unreachable` itself uses normal delay logic. That instance's other issues are frozen while it's down; on return they're compared to the frozen state, so issues that cleared during the outage send "resolved" — intended.
- **Mapping**: listener → `discovery_listener` key per listen address; discovery → key per discovery server name. Counts in titles never part of keys.
- **Settings changes** apply on the next tick. State is tracked for every type regardless of enabled flags; enabling a type/channel later does not announce already-active issues (only new changes).

## Left to the builder
Table schemas, module split, exact page styling, debounce mechanics.
