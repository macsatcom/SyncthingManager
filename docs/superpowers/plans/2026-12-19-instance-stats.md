# Instance Stats & History Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Per-instance health snapshot plus 24h/7d trend graphs (memory, traffic, data synced, still to sync), sourced only from the Syncthing API.

**Architecture:** A `StatsSampler` background task (started in `create_app` lifespan next to `NotifyRunner`) records one sample per online instance every 5 minutes into a new `stats_samples` table (migration v3), pruning > 7 days. Pure functions turn samples into series (traffic rates, downsampling) and series into inline SVG. The instance Overview tab and overview cards render from the DB only.

**Tech Stack:** FastAPI, Jinja2/HTMX, SQLite, pytest + respx.

**Spec:** `docs/superpowers/specs/2026-12-19-instance-stats-design.md`

## Global Constraints

- Syncthing API only; no new Python or JS dependencies.
- Sample interval 300 s, retention 7 days (604800 s).
- Page renders never call Syncthing; they read `stats_samples` (and existing listener state).
- Offline/failed instance → no sample row (gap). Counter decrease between samples → no rate point.
- 7d view downsampled to ≤ 1 point per hour (bucket average); 24h shows raw points.
- Tests: `docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm app pytest -q`.
- New schema only via a new `MIGRATIONS` entry; never edit v1/v2.

## Review Focus

1. **Gap after downtime drawn as a straight line**: a missing stretch (> 2× interval between samples) must break the SVG polyline, not join across it. Tested in Task 2.
2. **Syncthing restart resets byte counters**: first sample after restart must not produce a negative or huge spike. Tested in Task 2.
3. **Brand-new instance / zero or one sample**: page renders "No data yet" instead of crashing or drawing a degenerate graph. Tested in Task 3.
4. **Flat series (all equal values, e.g. need=0)**: SVG scaling must not divide by zero. Tested in Task 2.
5. **Instance deleted**: its samples are removed and the sampler skips it. Tested in Task 1.

---

### Task 1: Storage and sampler

**Files:**
- Create: `app/stats/__init__.py`, `app/stats/store.py`, `app/stats/sampler.py`, `tests/test_stats_sampler.py`
- Modify: `app/migrations.py` (add `_v3`), `app/main.py` (lifespan start/stop, `app.state.stats`), `app/routes/instances.py` (delete → `stats.delete_instance`), `tests/test_migrations.py` (version now 3)

**Interfaces:**
- Produces:
  - Migration v3: `CREATE TABLE stats_samples (instance_id INTEGER NOT NULL, time REAL NOT NULL, rss_mib REAL, in_bytes INTEGER, out_bytes INTEGER, global_bytes INTEGER, need_bytes INTEGER, PRIMARY KEY (instance_id, time))`; `CREATE TABLE stats_info (instance_id INTEGER PRIMARY KEY, num_cpu INTEGER, memory_mib INTEGER, hash_perf REAL, platform TEXT, time REAL)`.
  - `@dataclass Sample(time: float, rss_mib: float | None, in_bytes: int | None, out_bytes: int | None, global_bytes: int | None, need_bytes: int | None)`; `@dataclass Info(num_cpu, memory_mib, hash_perf, platform, time)`.
  - `class StatsStore(path)`: `add(instance_id, Sample)`, `set_info(instance_id, Info)`, `get_info(instance_id) -> Info | None`, `samples(instance_id, since: float) -> list[Sample]` (time ascending), `latest(instance_ids) -> dict[int, list[Sample]]` (last 2 per instance), `prune(older_than: float)`, `delete_instance(instance_id)`.
  - `async collect(client, state: InstanceState, now: float) -> tuple[Sample, Info]`: one `GET /rest/svc/report` (rss=`processRSSMiB`, `numCPU`, `memorySize`, `hashPerf`, `platform`) and one `GET /rest/system/connections` (`total.inBytesTotal/outBytesTotal`); `global_bytes`/`need_bytes` = sums of `globalBytes`/`needBytes` over `state.folder_status` values (already kept fresh by the listener — no per-folder calls).
  - `class StatsSampler(app, store, interval=300, retention=604800, clock=time.time)`: `tick()` samples every instance whose listener state is `online`, via `listener.client`; exceptions per instance are logged and skipped; prunes each tick. `start()` ticks once immediately, then every `interval`; `stop()` like `NotifyRunner`.
  - Deviation from spec (deliberate): data sizes come from the listener's `folder_status` (the same `/rest/db/status` payload, already refreshed by events) instead of extra per-folder calls.

- [ ] **Step 1: Write failing tests** (`tests/test_stats_sampler.py`, respx for the two endpoints, fake listener objects with `.state` and a real `SyncthingClient`):
  - `test_collect_maps_fields`: report `{"processRSSMiB": 41, "numCPU": 4, "memorySize": 11704, "hashPerf": 1913.6, "platform": "linux-amd64"}`, connections total in=100/out=50, folder_status `{a: {globalBytes: 10, needBytes: 1}, b: {globalBytes: 5, needBytes: 0}}` → Sample(rss 41, 100, 50, 15, 1), Info(4, 11704, 1913.6, "linux-amd64").
  - `test_tick_skips_offline_and_failing`: two instances, one `online=False`, one whose report returns 500 → zero rows, no exception.
  - `test_start_ticks_immediately`: `start()` then yield to the loop → one row for the online instance.
  - `test_tick_prunes_old`: row at `now-604801` removed after tick.
  - `test_delete_instance_removes_samples`: POST `/instances/{id}/delete` → `samples(id, 0) == []` and `get_info(id) is None`.
  - In `test_migrations.py`: expected version `3` and `stats_samples` in tables.
- [ ] **Step 2: Run** → FAIL (import error).
- [ ] **Step 3: Implement**; wire `app.state.stats = StatsStore(db_path)` and sampler start/stop in lifespan (after notify runner).
- [ ] **Step 4: Run full suite** → PASS.
- [ ] **Step 5: Commit** `feat(stats): sample Syncthing metrics every 5 min`.

### Task 2: Series and SVG rendering

**Files:**
- Create: `app/stats/series.py`, `app/stats/svg.py`, `tests/test_stats_series.py`

**Interfaces:**
- Consumes: `Sample`.
- Produces:
  - `Point = tuple[float, float]` (time, value).
  - `gauge(samples, attr: str) -> list[Point]` (skips `None`).
  - `rate(samples, attr: str) -> list[Point]`: bytes/s between consecutive samples at the later time; omitted when the counter decreased or either value is `None`.
  - `downsample(points, bucket_s: float) -> list[Point]`: average per bucket, time = bucket start.
  - `split_gaps(points, max_gap: float) -> list[list[Point]]`.
  - `sparkline(segments: list[list[Point]], t0: float, t1: float, width=320, height=48, fmt=Callable[[float], str]) -> markup string`: one `<polyline>` per segment, x by time in [t0, t1], y scaled to series min..max (flat series → mid-height); each vertex gets a `<title>` with `fmt(value)` + local time for hover via small invisible `<circle>`s; `role="img"` and `aria-label`.

- [ ] **Step 1: Failing tests:**
  - `test_rate_basic`: in 0→3000 over 300 s → `[(300, 10.0)]`.
  - `test_rate_counter_reset_skipped`: 5000 → 100 → 400 (300 s steps) → only the 100→400 point `(600, 1.0)`.
  - `test_downsample_hourly`: 12 points within one hour, values 0..11 → one point value 5.5.
  - `test_split_gaps`: times 0,300,600,2400,2700 with max_gap 600 → two segments of 3 and 2.
  - `test_sparkline_flat_series`: all values 0 → no `nan`/`inf` in output, contains `<polyline`.
  - `test_sparkline_segments`: two segments → two `<polyline` occurrences.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(stats): series math and SVG sparklines`.

### Task 3: UI

**Files:**
- Create: `app/templates/_stats.html`, `app/routes/stats.py`, `tests/test_stats_routes.py`
- Modify: `app/main.py` (include router), `app/templates/instance_detail.html` (overview tab includes stats block), `app/routes/overview.py` `_cards` + `overview_instances.html` (compact line), `app/static/app.css`

**Interfaces:**
- Consumes: `StatsStore`, `series.*`, `sparkline`, existing `human_bytes` filter.
- Produces: `GET /i/{iid}/stats?range=24h|7d` (invalid → `24h`) → HTML fragment `_stats.html`, loaded in the overview tab with `hx-get ... hx-trigger="load, refresh from:body"`. Range links swap the same container.
- Fragment content: info line (`{num_cpu} CPUs · {memory} RAM · hashing {hash_perf:.0f} MB/s · {platform}`), then four rows: label, current value, sparkline — "Syncthing memory" (rss MiB), "Traffic in / out" (two sparklines, rates as bytes/s via `human_bytes` + "/s"), "Data synced" (global_bytes), "Still to sync" (need_bytes). 24h: raw points, `max_gap=900`; 7d: `downsample(…, 3600)`, `max_gap=7200`. Fewer than 2 samples → `<p class="muted">No data yet – first readings appear within 5 minutes.</p>`.
- Overview card line (only when ≥1 sample): `{rss} MiB · ↓{in}/s ↑{out}/s · {global}` using `StatsStore.latest`; traffic omitted with < 2 samples.

- [ ] **Step 1: Failing tests** (`create_app` with `password=None`, insert samples directly via `app.state.stats`, a fake listener on `app.state.listeners` like existing detail-page tests do):
  - `test_stats_fragment_no_data`: no samples → contains `No data yet`.
  - `test_stats_fragment_24h`: 3 samples 300 s apart ending now → contains `Syncthing memory`, 5 `<svg` (memory, in, out, synced, need), current memory value text.
  - `test_stats_fragment_7d_and_bad_range`: `range=7d` → 200; `range=evil` → same as 24h (contains `aria-current` on 24h link).
  - `test_overview_card_shows_stats_line`: two samples → card HTML contains `MiB` and `/s`.
  - `test_stats_requires_auth`: with password set, unauthenticated `GET /i/1/stats` with `HX-Request` → 401.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Full suite** → PASS. Manual: run `docker-compose.test.yml` + the prod image on a spare port with both test instances registered; immediately the page shows the info line and "No data yet"; after ≥ 5 min (second sample) graphs and the card line appear.
- [ ] **Step 5: README** — short "Instance stats" section: what is shown, 5-min/7-day sampling, what Syncthing can't report (CPU %, machine RAM in use, free disk) and the `minDiskFree` tip.
- [ ] **Step 6: Commit** `feat(stats): instance stats panel and overview line`.
