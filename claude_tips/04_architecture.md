# Architecture Patterns

Structural decisions that pay off over the life of a project. These are patterns that work well with Claude Code specifically.

> Async backend patterns (FastAPI + SQLModel, DB-backed job queues, background workers, two-phase ingestion) live in [05_fastapi_async_patterns.md](05_fastapi_async_patterns.md).

---

## Project layout

### Separate concerns by layer, not by feature

Organize by what things ARE (routes, models, hooks, components) rather than by what feature they belong to. This is counterintuitive for large apps but works well for projects up to ~10k LOC.

```
# Good layout for a medium project
backend/
  app.py          — entry point / factory
  config.py       — all configurable values
  models.py       — all DB access (one class)
  categories.py   — domain constants
  routes/
    api_routes.py       — JSON API
    static_routes.py    — file serving
frontend/src/
  api.ts          — all fetch calls
  types.ts        — all TypeScript types
  hooks/          — stateful logic (one hook per concern)
  components/     — pure UI (receive props, emit events)
  pages/          — compose hooks + components into screens
  constants/      — shared constants (labels, enums)
```

### One entry point, registered blueprints/routers

Flask: one `create_app()` factory that registers blueprints.
Express: one `app.ts` that mounts routers.
React: one `App.tsx` that contains the router.

Don't scatter `app.use()` or `app.route()` calls across files.

### Config in one place

```python
# config.py — everything configurable lives here
class Config:
    EXTERNAL_MANGA_DIR = os.getenv("MANGA_DIR", "G:/manga/")
    DB_PATH            = os.getenv("DB_PATH", "folders.db")
    IMAGE_EXTENSIONS   = (".jpg", ".jpeg", ".png", ".webp", ".gif")
    CATEGORY_FILE      = "category.txt"
```

Every other file imports from `config.py`. No scattered `os.getenv()` calls.

---

## API design

### JSON API shape

Consistent response envelopes make the frontend simpler:

```json
// List response
{
  "page": 1,
  "items": 20,
  "total_pages": 5,
  "total_count": 94,
  "folders": [...]
}

// Single resource
{
  "id": 12345,
  "name": "[12345] Title",
  "category": "like",
  ...
}

// Error
{
  "error": "Folder not found"
}
```

Always return `total_count` in list responses — the frontend needs it to show "94 results" in the header.

### Route naming

```
GET  /api/folders              — list (paginated)
GET  /api/folders/:id          — single item
POST /api/folders/:id/category — update a sub-resource
```

Don't encode actions as query params (`?action=update`). Use HTTP verbs and nested paths.

### Serialize at the boundary

Build a `_serialize_item(row)` function in your route module. It takes raw DB rows and returns JSON-safe dicts. This keeps serialization logic in one place and out of the data layer.

```python
def _serialize_folder(row):
    folder_id, name, cover_image, metadata_json, category = row
    metadata = json.loads(metadata_json) if metadata_json else {}
    return {
        "id": folder_id,
        "name": name,
        "title": metadata.get("title") or name,
        "cover_url": url_for("manga.serve_image", folder_id=folder_id, filename=cover_image)
                    if cover_image else None,
        "category": category or "default",
        ...
    }
```

---

## Frontend state management

### URL as state store

For apps where users share links or use the back button, keep all filter/navigation state in the URL query string.

```
/library?page=2&items=20&mode=like&sort=updated_desc&artist=Someone
```

The React hook reads from `useSearchParams`, writes back to `useSearchParams`. The URL is the source of truth.

### Separate applied vs. buffered state

Text inputs that require a "Search" click are buffered. Mode/sort chips that take effect immediately are not.

```ts
type QueryState = {
  mode: string;      // immediate — in URL, drives API call
  sort: Sort;        // immediate — in URL, drives API call
  title: string;     // applied on Search click
  artist: string;    // applied on Search click
  tag: string;       // applied on Search click
  page: number;
  items: number;
};

type DraftState = {
  title: string;    // buffered in inputs
  artist: string;
  tag: string;
};
// Note: mode and sort are NOT in DraftState
```

### Custom hooks own their domain

One hook per concern. The hook owns all state, effects, and callbacks for that concern. Pages just compose hooks.

```ts
// useFolders: query state, pagination, fetch, URL sync
// useCategory: optimistic updates, toast notifications
// useFolderDetail: single folder fetch, image list
// useKeyboard: reader keyboard navigation

// LibraryPage just uses them:
const { folders, query, setMode, ... } = useFolders();
const { changeCategory, toast } = useCategory(updateFolderCategory);
```

### Stable callbacks via useCallback

Callbacks passed to child components should be stable (don't recreate on every render). Use `useCallback` with the correct dependency array, or the `useRef` trick for callbacks that close over frequently-changing state.

```ts
// useRef trick — always stable reference, always reads current state
const queryRef = useRef(query);
queryRef.current = query;

const doSomething = useCallback(() => {
  // reads current query without queryRef being in the dep array
  console.log(queryRef.current);
}, []); // stable forever
```

---

## Database

### Indexed columns for every filter

Any column you filter by in a WHERE clause needs an index:

```sql
CREATE INDEX IF NOT EXISTS idx_folders_category ON folders (category);
CREATE INDEX IF NOT EXISTS idx_folders_title    ON folders (title);
CREATE INDEX IF NOT EXISTS idx_folders_artist   ON folders (artist);
CREATE INDEX IF NOT EXISTS idx_folders_mtime    ON folders (folder_mtime);
```

Without indexes, every filter is a full table scan.

### Denormalized columns for derived data

If you're filtering or sorting on a value that lives inside a JSON blob, extract it into its own column:

```sql
-- Bad: filters scan the entire JSON string including false-match fields
WHERE metadata_json LIKE '%artist_name%'

-- Good: dedicated column, indexed
WHERE artist LIKE '%artist_name%'
```

Backfill via `json_extract`:
```sql
UPDATE folders SET artist = json_extract(metadata_json, '$.artist') WHERE artist IS NULL;
```

### WAL mode for concurrent access

```python
cursor.execute("PRAGMA journal_mode=WAL;")
cursor.execute("PRAGMA synchronous=NORMAL;")
```

Enables reads concurrent with writes. Use for any DB that gets written to while the server is running.

---

## The dual-state pattern (file + DB)

When data must persist to both a file on disk and a DB row:

1. Write the file first
2. Then commit to DB

A crash between step 1 and 2 is recoverable (rescan the folder to sync the file → DB).
A crash between DB commit and file write is harder to detect (DB says one thing, file says another).

```python
# Write category.txt BEFORE DB commit
with open(cat_path, 'w', encoding='utf-8') as f:
    f.write(category)
cursor.execute("UPDATE folders SET category = ? WHERE id = ?", (category, folder_id))
conn.commit()  # if this fails, the file is already correct; next rescan will fix the DB
```

---

## SPA + Flask serving pattern

For a single-page React app served by Flask:

```python
# Build output goes to static/dist/
# Flask serves index.html for any non-API, non-asset path

@app.route("/", defaults={"path": ""})
@app.route("/<path:path>")
def serve_spa(path):
    if path.startswith("api/") or path.startswith("manga/"):
        return abort(404)
    index_path = os.path.join(app.static_folder, "dist", "index.html")
    return send_file(index_path)
```

The React router handles client-side routing. Flask just needs to return `index.html` for every non-API path.

---

## Long-running scripts

### Configuration block at the top

All tunable values go at the top of the file as module-level constants — not buried in function bodies. This is how Claude and the user find knobs without reading the whole script.

```python
# ── CONFIGURATION ──────────────────────────────────────────────────────────
PAGES          = "1-30"
WORKERS        = 4
DRY_RUN        = False
CHUNK_SIZE     = 5
RETRY_WAIT_MINUTES = 30
# ── internals (do not edit) ────────────────────────────────────────────────
```

### Scan large directories once — never per-item

Calling `os.listdir()` or `Path.iterdir()` inside a loop over thousands of items is the most common performance mistake in file-heavy scripts. A 45k-entry directory on a spinning disk takes seconds per scan.

```python
# Bad — scans the whole directory for every gallery
for gallery_id in gallery_ids:
    if any(p.name.startswith(f"[{gallery_id}]") for p in output_dir.iterdir()):
        skip()

# Good — scan once, check in O(1)
existing = {int(m.group(1)) for p in output_dir.iterdir()
            if (m := re.match(r"^\[(\d+)\]", p.name))}
for gallery_id in gallery_ids:
    if gallery_id in existing:
        skip()
```

If scanning is still too expensive (e.g. 45k folders on a slow drive), skip the disk check entirely and let the downstream operation handle it — e.g. `download_gallery(overwrite=False)` already checks individual files.

### Checkpoint/resume for resumable scripts

Any script that runs for more than a few minutes needs a checkpoint file so it can resume after a crash or Ctrl+C.

```python
class Checkpoint:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.completed: set[int] = set()
        self.failed: set[int] = set()

    def load(self) -> None:
        if self.path.exists():
            data = json.loads(self.path.read_text())
            self.completed = set(data.get("completed", []))
            self.failed = set(data.get("failed", []))

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({
            "completed": sorted(self.completed),
            "failed": sorted(self.failed),
        }, indent=2))
        tmp.replace(self.path)   # atomic on same filesystem
```

Key rules:
- Write `tmp` then rename — never write directly to the checkpoint file (partial writes corrupt it)
- Save after every unit of work (every gallery, every page) — not just at the end
- The `--resume` flag loads the checkpoint; `--reset` deletes it before starting

### Subprocess Ctrl+C on Windows

On Windows, Ctrl+C sends the signal to all processes in the group. If a parent script calls `subprocess.run()`, the parent also gets the `KeyboardInterrupt` before the child exits — causing a traceback instead of a clean stop.

```python
# Bad — KeyboardInterrupt propagates up before child exits
result = subprocess.run(cmd)

# Good — catch it in the parent
try:
    result = subprocess.run(cmd)
except KeyboardInterrupt:
    print("Interrupted")
    sys.exit(130)
```

---

## What to avoid

**Two sources of truth for the same data.** Pick one (DB, file, env var) and read from it everywhere. Sync in one direction only.

**Business logic in route handlers.** Route handlers parse input, call the data/service layer, serialize output. That's it. No SQL, no file I/O, no business rules.

**Circular imports.** `models.py` should not import from `routes/`. Routes import from models. Data flows one way.

**`import *` from a module.** Always import named symbols. `from models import *` makes it impossible to grep for where something is used.

**God objects.** A class with 30 methods is doing too much. Split by responsibility.
