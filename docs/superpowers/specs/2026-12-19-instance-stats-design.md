# Instance stats & history – design

## Intent
A quick health look per Syncthing instance plus a small trend graph (24h / 7d), using **only the Syncthing REST API** —
no agents, exporters or other software on the servers.

## Goals
- Snapshot per instance: version, platform, uptime, CPU count, machine RAM total, Syncthing process memory (RSS),
  hashing speed, current traffic in/out, synced data size, bytes still to sync.
- History graphs on the instance Overview tab: Syncthing memory, traffic in/out (rate), data synced (global bytes sum),
  still to sync (need bytes sum). Range switch 24h / 7d.
- One compact stats line on each overview card (memory · traffic · data size).

## Non-goals
- CPU %, machine RAM in use, free disk space (not exposed by Syncthing; `cpuPercent` is always 0).
- Alerts/thresholds on these metrics, zoom/pan, export, per-folder graphs.

## Anti-goals
- Adding a JS charting library or any non-Syncthing data source.
- Slowing down page loads: graphs render from the local DB, never by calling instances at page time.

## Approaches
- **A (chosen):** manager samples every 5 min into SQLite, keeps 7 days, server-rendered inline SVG line graphs with
  hover titles. No new dependencies; fits the Jinja/HTMX app.
- B: same storage, Chart.js client graphs — nicer interaction, but adds a library and JSON endpoints. Can replace A's
  rendering later without changing storage.
- Browser-only live graph — rejected: no history beyond the open tab.

## Decided
- Sources: `/rest/svc/report` (`processRSSMiB`, `memorySize`, `numCPU`, `hashPerf`, `platform`, `uptime`),
  `/rest/system/connections` (`total.inBytesTotal/outBytesTotal`), `/rest/db/status` per folder (`globalBytes`,
  `needBytes`).
- Sample every 5 min, retain 7 days (new migration v3, table of samples per instance; pruned with the sampler).
- Traffic rate = delta of byte totals between consecutive samples / elapsed time; a drop in totals (Syncthing restart)
  yields no rate point rather than a negative one.
- Offline instance: no sample is stored; the graph shows a gap.
- 7d view downsampled to ~1 point/hour for drawing.

## Builder's calls (mine, correctable)
- Sampler runs as a background task next to the notify runner; one failing instance doesn't stop others.
- Snapshot "current traffic" = rate from the last two samples (not a live reading).
- Graph look: small single-line SVGs matching existing CSS variables; range switch via `?range=24h|7d` HTMX swap.
