# UI redesign ("finished product" look)

## Intent
The UI works but looks like a prototype. Goal: make it look like a polished,
finished product. Purely visual — screens, flows and behaviour stay the same.

## Goals
- Calm, modern ops-dashboard aesthetic (reference: Linear, Vercel, Tailscale admin).
- Coherent design tokens: colour palette, type scale, spacing, radii, shadows.
- Light and dark mode (prefers-color-scheme), as today.
- Consistent status colours (ok / syncing / warning / error / offline).
- Sidebar with icons, polished page headers, cards, tables, forms, buttons, pills, tabs, empty states.
- Restyled Cytoscape mesh using the same palette.

## Non-goals
- No new features, no changed routes, workflows or information architecture.
- No frontend build step / framework (stay Jinja + htmx + plain CSS).

## Anti-goals
- Breaking htmx targets/ids, SSE refresh, or existing tests.
- Heavy external assets (no CDN fonts/icon fonts; inline SVG icons only, works offline).

## Constraints
- Templates in `app/templates`, single stylesheet `app/static/app.css`.
- Element ids and `hx-*` attributes must be preserved; tests may assert on text.
- Runs in Docker; tests: `$D run --rm app pytest`.

## Approaches
1. **OpenDesign designs ~4 key screens, port the system everywhere** — chosen.
   Best quality/effort; one generation run, then port to CSS + light template edits.
2. OpenDesign mocks all ~28 screens — most faithful but many long runs of
   near-duplicate table/form screens; rejected.
3. CSS-only restyle without OpenDesign — fastest but ignores the request and is
   capped by current markup; rejected.

## Design
1. Create an OpenDesign project "SyncthingManager UI" and commission one run
   producing a design system + mockups of: Overview, Instances list, an edit
   form (folder edit), Login. Brief includes real screen contents from the app.
2. Pull the artifact (`get_artifact`); extract tokens and components.
3. Rewrite `app/static/app.css` around those tokens; add inline SVG icon macro
   (`_icons.html`) for the sidebar.
4. Update `base.html` and templates for structure the look needs (page headers,
   card wrappers, table wrappers, empty states), keeping ids/hx attributes.
5. Verify: full test suite passes; manual visual check of every screen in light and dark.

## Left to the builder
Exact palette/type values (taken from the OpenDesign output), per-template markup details.
