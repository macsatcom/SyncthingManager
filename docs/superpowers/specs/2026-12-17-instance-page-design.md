# Instance page — Design (short)

## Intent
From the Instances page there is no way into an instance's folders/devices/settings. Owner wants to pick or expand an instance and reach *all* its settings: the manager connection ("Edit" today), per-folder/per-device settings, and Syncthing's own instance-wide settings (like the stock GUI "Settings" dialog).

## Goals
- `/instances`: name links to `/i/{id}`; each row expandable (`<details>`) listing folders (label, path, state, failed-item count) linking to folder edit.
- `/i/{id}` with tabs (query `?tab=`; default overview):
  1. **Overview**: online/error, version, uptime, device ID, error/warning counts for this instance (from `collect_issues`), restart-required + Restart button.
  2. **Folders**: label, path, type, state, shared-with count, failed items → existing folder edit.
  3. **Devices**: name, ID, connected, addresses → existing device edit (own device marked).
  4. **Syncthing settings**: groups General (own device name via `/rest/config/devices/{myID}`), Connections (listen addresses, global/local discovery, announce servers, relays, NAT), Bandwidth (maxSend/Recv, limitBandwidthInLan), GUI (user, password write-only, theme), Defaults (`/rest/config/defaults/folder`, `/defaults/device`, `/defaults/ignores`), Advanced (remaining scalar options).
  5. **Connection**: the manager's instance record form (existing edit), embedded.
- All Syncthing writes: preview (before/after diff) → apply with fingerprint staleness check (same behaviour/wording as folder edit), full-object PUT of fetched object with only edited fields changed; restart-required shown after apply.

## Non-goals / anti-goals
- GUI address, API key, TLS, LDAP: read-only (changing them would cut the manager off).
- Password: blank = unchanged; non-empty sent as plaintext (Syncthing hashes it).
- No new cross-instance editing.

## Approach
Extend existing `config_edit` preview/apply machinery (fingerprint, diff, typed advanced scalars) to the options/gui/defaults objects rather than a new mechanism.

## Left to builder
Tab styling, exact field lists inside groups beyond those named, module split.
