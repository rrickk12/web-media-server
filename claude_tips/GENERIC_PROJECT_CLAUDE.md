# CLAUDE.md — [Project Name]

> Copy this file to the root of a new project and fill in the bracketed sections.
> Delete sections that don't apply. Every section that stays must have real content — no placeholders in production.

---

## What this is

[One paragraph. What the tool does, who uses it, what produces its data, what makes it non-obvious.
Example: "Self-hosted dashboard that reads X from Y and serves Z. Flask backend indexes [data source]
into SQLite and exposes a JSON API. React + TypeScript SPA handles browsing and interaction.
[One key quirk about the data model or folder structure that Claude needs to know upfront.]"]

---

## Commands

```sh
# Start the backend (port 5001)
python app.py

# Scan / seed the database
python models.py

# Full rescan from scratch
python models.py --reset

# Build the frontend (outputs to static/dist)
cd frontend && npm run build

# Frontend dev server with hot reload
cd frontend && npm run dev -- --host --port 5173

# Run tests
pytest -x
```

> List every command someone would need on day one. If `flask run` requires an env var, write it.
> If a command must be run from a specific directory, say so.

---

## Architecture

```
app.py              Flask factory — registers blueprints, serves SPA from static/dist
config.py           All configurable paths and constants (no scattered os.getenv calls)
models.py           [ProjectDB] class — ALL database access lives here, nowhere else
categories.py       Domain constants and validation helpers
routes/
  api_routes.py     JSON API consumed by the React SPA
  static_routes.py  Image / file serving + SPA catch-all
frontend/src/
  App.tsx           Root router
  api.ts            All fetch wrappers — one function per endpoint
  types.ts          All TypeScript interfaces for API shapes
  hooks/            Stateful logic — one hook per concern
  components/       Pure UI — receive props, emit events, no direct fetching
  pages/            Compose hooks + components into screens
  constants/        Shared labels, enums, lookup tables
script_util/        One-off maintenance scripts — do not import from app code
.env                Secrets (gitignored) — NEVER commit
```

---

## Key data flow

1. `python models.py` scans [data source], writes to [db_name].db
2. Flask serves the built SPA from `static/dist` for all non-API routes
3. SPA calls `GET /api/items` (paginated list) and `GET /api/items/:id` (detail)
4. [Describe the main write operation, e.g. category/status changes]
5. [Describe any background or scheduled work]

---

## Database schema

```sql
CREATE TABLE items (
    id           INTEGER PRIMARY KEY,
    name         TEXT UNIQUE,
    title        TEXT,              -- extracted from metadata for indexed search
    category     TEXT,              -- one of ALLOWED_CATEGORIES or NULL
    metadata_json TEXT,             -- raw source JSON
    created_at   REAL               -- Unix timestamp (st_mtime or API field)
);

CREATE INDEX IF NOT EXISTS idx_items_category  ON items (category);
CREATE INDEX IF NOT EXISTS idx_items_title     ON items (title);
CREATE INDEX IF NOT EXISTS idx_items_created   ON items (created_at);
```

> Paste the actual CREATE TABLE statements — never approximate.
> Every column that is filtered or sorted on needs an index.
> If you filter on a value inside a JSON blob, extract it into its own column and index that instead.

---

## API response shapes

```json
// List — always include total_count
{
  "page": 1,
  "items": 20,
  "total_pages": 5,
  "total_count": 94,
  "data": [{ "id": 1, ... }]
}

// Single resource
{ "id": 1, "name": "...", "category": "default", ... }

// Error
{ "error": "Item not found" }
```

---

## Conventions

### Backend
- All DB access goes through `[ProjectDB]` in `models.py` — no raw SQL anywhere else
- Validate with the `is_valid_*()` helpers — never compare against constant lists inline
- All configurable values (paths, ports, limits) live in `config.py` — no magic values inline
- Route handlers only: parse input → call model → serialize → return. No SQL, no file I/O here
- Parameterized queries only — never f-string SQL

### Frontend
- Named exports only — no default exports for components or hooks
- No `any` without a justifying comment
- CSS custom properties only — never hardcode `#hex` or magic `px` values in component CSS
- Every interactive element has 4 states: default, hover, active, focus-visible. Never `outline: none`
- Animate only `transform` and `opacity` — never `width`, `height`, `top`, `left`
- `prefers-reduced-motion` — wrap animated transitions in a media query
- URL-driven state — filter/pagination/sort params live in the query string so back-button works
- File limit ~300 lines — split if exceeded

### Scripts (`script_util/`)
- Configuration block at the top as module-level constants — not buried in functions
- Never scan a large directory inside a loop — scan once, build a set, check in O(1)
- Checkpoint/resume pattern for anything that runs > 5 minutes (atomic JSON, tmp → rename)
- `subprocess.run()` wrapped in `try/except KeyboardInterrupt` on Windows

---

## Design tokens

Defined in `frontend/src/index.css`. Always use these — never hardcode values.

```
Surfaces:  --bg  --bg-elevated  --bg-hover
Borders:   --border  --border-hover
Text:      --text  --text-muted
Accent:    --accent  --accent-dim
Radii:     --radius-sm  --radius  --radius-lg
Shadows:   --shadow  --shadow-lg
```

---

## .gitignore (minimum)

```
.env
*.key
*.db
__pycache__/
*.pyc
node_modules/
frontend/dist/
static/dist/
```

---

## Known issues / do not regress

> Fill this in as you discover bugs and fix them. Examples:

- `flask run` requires `FLASK_APP=app` — there is no module-level `app` variable
- `!id` returns true for `id=0` — use strict `=== null` checks for numeric IDs
- Filtering on `metadata_json LIKE '%value%'` matches unrelated fields — always use extracted columns
- `iterdir()` on a 45k-entry directory takes seconds — scan once at startup, never per-item
- Windows: `subprocess.run()` raises `KeyboardInterrupt` in the parent when child receives Ctrl+C — wrap in try/except

---

## Stop and ask before proceeding if

- A new Python or npm dependency is needed
- A change modifies the database schema
- A change alters a public API route signature (shape or URL)
- The estimated diff is > 400 LOC or > 8 files
- Something requires a destructive git operation (reset --hard, force push, rm -rf)
- A script will write to or delete production data

---

## What NOT to do

- Don't add code to scratch files — they will be deleted
- Don't write raw SQL outside `models.py`
- Don't hardcode paths — read from `config.py`
- Don't scan the output directory inside loops — scan once and cache
- Don't commit `.env`, `*.db`, or `*.key` — ever
- Don't add backwards-compat shims for things that no longer exist
- Don't add error handling for impossible states — trust the framework and the data layer
