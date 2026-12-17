# SMS gateway channel (SIM7600) — Design (short)

## Intent
Native notification channel for the owner's self-hosted SMS gateway https://github.com/macsatcom/sms-gateway-sim7600 (Apprise can't produce its `{to, message}` body).

## Gateway API (from its README)
- `POST /sms/send`, header `X-API-Key`, JSON `{"to": "+45…", "message": "…"}` → `202 {"ok": true, "message_reference": n}`; >160 chars auto-split by gateway.
- `GET /health` (no auth) → `{"status":"ok",…}`; `GET /status` (auth) → `signal_dbm`, `network_registration_text`, …
- Restricted port 8007 exposes only health/status/send — recommended.

## Decisions
- Channel kind `sms_gateway`; stored in existing channels table using URL field `smsgw(s)://{api_key}@{host}:{port}/{to1}/{to2}…` (http → smsgw, https → smsgws); `mask_url` hides the key.
- Form: gateway URL (http(s)://host:port), API key (secret, blank on edit keeps old), recipients one per line (`^\+\d{6,15}$`).
- Message: full text (owner choice B, gateway splits): `[SM] <title>\n<instance> · <text>` with ✅/⏰ prefixes like other channels.
- Send: one POST per recipient concurrently via httpx, 15 s timeout; success requires HTTP 2xx and `ok: true`; any recipient failing → channel send raises (feed shows not delivered); errors never include the key.
- Test button: `GET /status` → show registration text + dBm, then send "Test from SyncthingManager" to all recipients; report per-recipient result.
- Same routing matrix/hold-down/cap as other channels; new channel unticked.

## Non-goals
Receiving SMS, GPS, SIM PIN management.
