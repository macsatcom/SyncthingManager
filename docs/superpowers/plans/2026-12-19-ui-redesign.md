# UI Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give SyncthingManager a polished, finished-product look without changing behaviour.

**Architecture:** OpenDesign generates a design system + 4 mockups; we port its tokens/components into `app/static/app.css`, add an inline-SVG icon macro, and lightly restructure templates while keeping ids/hx attributes.

**Tech Stack:** Jinja2, htmx, plain CSS, Cytoscape, OpenDesign MCP.

**Spec:** `docs/superpowers/specs/2026-12-19-ui-redesign-design.md`

## Global Constraints
- No new routes/features; no frontend build step; no CDN/web fonts/icon fonts (offline).
- Preserve every element `id`, `hx-*` attribute, form field `name`, and visible text tests assert on (e.g. `class="badge"`, `id="instance-%d"`).
- Light + dark via `prefers-color-scheme`.
- Tests: `docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm app pytest` must stay green.

## Review Focus
- Dark mode: every component (pills, flash, diff, warn badge, mesh) readable — today several hard-code light colours (`#fff3d6`, `#e3ecfb`, `#ccd`).
- Narrow screens (<700px): sidebar collapses usably.
- htmx-swapped fragments (`overview_instances`, `errors_list`, `_stats`) styled the same as full pages.
- Keyboard focus visible on all interactive elements.
- Long folder IDs / device IDs don't break table layouts (wrap/ellipsis).

---

### Task 1: Generate the design in OpenDesign
- [ ] Create project "SyncthingManager UI"; `start_run` with a brief describing the app (screens, real content: instances with online/offline, folders with idle/syncing/error states, mesh graph, pending badge counts), aesthetic (calm ops dashboard, Linear/Vercel/Tailscale), light+dark, system font stack, inline SVG icons, deliverable = one HTML file with tokens CSS + mockups of Overview, Instances, Folder edit form, Login.
- [ ] Poll `get_run` until succeeded; `get_artifact`; save to `docs/design/opendesign/` and commit.

### Task 2: Tokens + base layout
**Files:** Modify `app/static/app.css`, `app/templates/base.html`; Create `app/templates/_icons.html`.
- Produces: CSS custom properties (`--bg --surface --surface-2 --border --text --text-muted --accent --ok --warn --bad --info` + `*-bg` variants, `--radius`, `--shadow`), macro `icon(name)` in `_icons.html` (names: overview, instances, pending, errors, bell, plus, logout, settings).
- [ ] Rewrite token section and base styles (sidebar w/ icons, brand mark, main container, page-head, h1/h2) from the artifact.
- [ ] Update `base.html` nav to use `icon()`; keep `#err-badge` and its hx attrs.
- [ ] Run tests → PASS. Commit.

### Task 3: Components
**Files:** `app/static/app.css`.
- [ ] Restyle table, card, pill (all `st-*`), btn variants, form/input/select/textarea/fieldset, tabs, seg, flash, diff, badge variants, login, empty state (`.empty`). Replace hard-coded colours with tokens.
- [ ] Run tests → PASS. Commit.

### Task 4: Templates
**Files:** all `app/templates/*.html` as needed.
- [ ] Wrap tables in `.table-wrap` cards, add page subtitle/actions in `.page-head`, add `.empty` states where lists can be empty, style login card. No id/hx/name changes.
- [ ] Restyle Cytoscape in `overview.html` to read colours from CSS vars (`getComputedStyle`).
- [ ] Run tests → PASS. Commit.

### Task 5: Verify
- [ ] Start dev server; screenshot/check every page in light and dark, and at 600px width. Fix issues. Full test suite PASS. Commit.
