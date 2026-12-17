# External channels via Apprise — Design (short)

## Intent
First real notification channels: Telegram and Signal, via the Apprise library, keeping our effort mostly UI. Builds on the notification engine (`app/notify`).

## Goals
- Dependency `apprise` (pinned minor, 2.4.x) in the image.
- Channels are user-defined records: `id, name, kind (telegram|signal|apprise), apprise_url, enabled`. Stored in SQLite. Secrets plaintext (same policy as API keys); never re-rendered in full in the UI (mask token parts).
- Channel kinds in the UI:
  - Telegram: bot token + chat ID → `tgram://{token}/{chat_id}`.
  - Signal: API base (host:port, http/https) + from number + to numbers (one or more) → `signal(s)://{host}:{port}/{from}/{to1}/{to2}`; requires bbernhard/signal-cli-rest-api.
  - Custom: raw Apprise URL.
- Channels page `/notifications/channels`: list, add, edit, delete, enable/disable, **Test** (sends "Test from SyncthingManager" and shows success/failure).
- Each channel becomes a column in the existing types × channels matrix (channel key `ch:<id>`; `ui` stays). New channels start with nothing ticked (explicit opt-in). Deleting a channel removes its column/routing.
- Message format: title `[SM] <title>` (prefix "✅" for resolved, "⏰" for reminder), body `<instance> · <text>`; Apprise notify type mapped from severity (error→failure, warning→warning, info→info). Sending runs in a thread (`asyncio.to_thread`) with a timeout so a slow service can't stall the engine.
- Feed records which channels succeeded (existing behaviour) and shows failures.
- **Resolved hold-down** (prerequisite for phone channels): per type setting "resolve after clear for N minutes" (default 5). A resolved notification is only sent once the issue has been absent that long; if it reappears within the hold-down, nothing is sent and the issue stays active (no new appear). Shown in settings next to delay.
- docker-compose: optional `signal-api` service (bbernhard/signal-cli-rest-api, MODE=native, volume `./data/signal`, port 127.0.0.1:9922→8080) under compose profile `signal` (not started by default). README section: Telegram bot setup steps, Signal link-device steps (QR at `/v1/qrcodelink?device_name=syncthingmanager`).

## Non-goals
Attachments, per-channel message templates, Apprise API server, quiet hours.

## Approaches
1. Apprise library in-process — chosen (one dependency, mostly UI).
2. Apprise API server container — config split across two UIs.
3. Direct Telegram/Signal HTTP — no "anything else" path, more code.

## Owner decisions
Approach 1. Signal container: builder's call → optional compose profile (owner didn't specify).

## Left to builder
Form layout, masking format, exact timeout (≤15 s).
