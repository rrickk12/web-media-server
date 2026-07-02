# Code Conventions

Rules that prevent the most common mistakes. Copy what's relevant into your CLAUDE.md.

---

## General (any language)

### Source of truth — pick one, enforce it

Every piece of data or logic should have exactly one home. Duplication is the root cause of most bugs.

```
Bad:  CATEGORY_LABELS defined in FolderCard.tsx AND ReaderBar.tsx
Good: CATEGORY_LABELS defined in constants/categories.ts, imported everywhere
```

If you find yourself typing the same array or map in two files, extract it.

### No raw SQL outside the data layer

All DB access goes through one class or module. Callers never write SQL directly.

```python
# Bad — raw SQL in a route handler
cursor.execute("SELECT * FROM folders WHERE category = ?", (cat,))

# Good — call the data layer
db.get_folders_by_category(cat)
```

This makes schema changes safe (one place to update) and keeps route handlers testable.

### Validate at the boundary, trust everywhere else

Only validate input at system entry points: HTTP request handlers, CLI argument parsers, external API responses. Don't re-validate inside internal functions — that creates noise and false security.

```python
# Validate here (route handler — external input)
if category not in ALLOWED_CATEGORIES:
    return jsonify({"error": "Invalid category"}), 400

# Don't validate here (internal function — already validated upstream)
def update_category(folder_id, category):
    # No second ALLOWED_CATEGORIES check needed
    cursor.execute("UPDATE folders SET category = ? WHERE id = ?", ...)
```

Exception: use `assert` for internal invariants you want to catch in development.

### No feature flags, backwards compat shims, or "just in case" fallbacks

Don't write code to handle things that can't happen. No `if old_format: ... elif new_format: ...` unless you're in a migration window.

```python
# Bad — there's no old format in production
def parse_artist(value):
    if isinstance(value, str):  # "old format"
        return [value]
    elif isinstance(value, list):  # "new format"
        return value
    return []  # "just in case"

# Good — the DB always stores lists, this is already normalized upstream
def parse_artist(value: list[str]) -> list[str]:
    return value
```

---

## Python / Flask

> For async FastAPI + SQLModel projects (workers, job queues, async sessions), see [05_fastapi_async_patterns.md](05_fastapi_async_patterns.md) — the rules below still apply.

### Error handling

Raise exceptions early, catch them at the boundary (route handler or main entry point). Don't swallow exceptions silently.

```python
# Bad
try:
    result = do_thing()
except Exception:
    result = None  # silent failure

# Good
result = do_thing()  # let it raise; handler or middleware catches it
```

### Constants and config

All configurable values (paths, limits, allowed values) live in `config.py` or a `constants` module. Never hardcode paths, port numbers, or magic values inline.

```python
# Bad
cursor.execute("UPDATE folders SET category = ? WHERE id = ?", (cat, id))
# ... and 50 other files hardcode 'G:/rick/nh/'

# Good
from config import Config
folder_path = os.path.join(Config.EXTERNAL_MANGA_DIR, folder_name)
```

### File-first atomic writes (for dual-state operations)

When a change must update both a file on disk and a DB record, write the file first. A crash between the file write and the DB commit leaves a fixable state (rescan can recover). A crash after the DB commit but before the file write is harder to detect.

```python
# Write category.txt first, then commit to DB
with open(cat_path, 'w') as f:
    f.write(category)
cursor.execute("UPDATE folders SET category = ? WHERE id = ?", (category, folder_id))
conn.commit()
```

### Safe DB migration

When adding columns to an existing SQLite table:

```python
existing_cols = {row[1] for row in cursor.execute("PRAGMA table_info(folders)").fetchall()}
if "new_column" not in existing_cols:
    cursor.execute("ALTER TABLE folders ADD COLUMN new_column TEXT")
```

Never `DROP TABLE` and recreate in a migration unless you're certain it's a fresh install.

### Logging

- Module-level logger, never the root: `logger = logging.getLogger(__name__)`.
- Log in `key=value` form so lines are grep-able: `logger.info("scan complete: library_id=%s created=%s updated=%s", ...)`.
- Time the phases that matter (`time.perf_counter()` around startup, scans, batch work) and log the duration — "it got slow" bugs are undebuggable without a baseline.
- `logger.exception(...)` inside `except` blocks — it captures the traceback; `logger.error` does not.
- No `print()` in library/server code. `print` is for CLI scripts talking to a human.

### Naming

- Modules and functions: `snake_case`; classes: `PascalCase`; constants: `UPPER_SNAKE` at module top.
- Booleans read as predicates: `is_missing`, `has_next`, `recursive` — never `missing_flag`.
- Paired timestamps follow one scheme: `created_at` / `updated_at` / `started_at` / `finished_at`.
- Private helpers get a leading underscore and stay in the module that uses them.

---

## TypeScript / React

### Named exports only

Default exports make refactoring harder (the import name can drift from the component name). Use named exports everywhere.

```ts
// Bad
export default function FolderCard() { ... }

// Good
export function FolderCard() { ... }
```

### No `any`

`any` disables the type checker. If you can't type something, use `unknown` and narrow it, or write a comment explaining why `any` is unavoidable.

```ts
// Bad
const data: any = response.json();

// Good
const data = await response.json() as FolderListResponse;
```

### URL-driven state

All filter, pagination, and navigation state lives in the URL query string. This makes the back button work and makes pages shareable/bookmarkable.

```ts
// Bad — state in useState only
const [page, setPage] = useState(1);

// Good — state in URL
const [searchParams, setSearchParams] = useSearchParams();
const page = parseInt(searchParams.get("page") || "1");
```

### Immediate vs. buffered state

Some UI state should apply immediately (mode chips, sort order — user taps and sees results). Other state should be buffered (text inputs — user types then clicks Search).

Decide upfront which category each piece of UI falls into. Don't mix them in the same state object unless you handle the split explicitly.

```ts
// QueryState = applied (drives the API call)
// DraftState = buffered (lives in inputs, not yet applied)
type DraftState = { title: string; artist: string; tag: string };
// mode and sort are excluded from DraftState — they're immediate
```

### Falsy-zero checks

`!value` and `value || fallback` treat `0` as falsy. For IDs and counts, use strict null checks.

```ts
// Bug: folderId=0 maps to null
const folderId = Number(id) || null;

// Fix: strict check
const folderId = id !== undefined ? Number(id) : null;
if (folderId === null) return;
```

### Four-state interactive elements

Every button, link, and input needs these four states styled:
- `default` — resting state
- `:hover` — pointer over
- `:active` — being pressed
- `:focus-visible` — keyboard focus (never `outline: none` without a visible replacement)
- `:disabled` — where applicable

```css
.button { ... }
.button:hover:not(:disabled) { ... }
.button:active { ... }
.button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.button:disabled { opacity: 0.35; cursor: not-allowed; }
```

### Animate only transform and opacity

Animating `width`, `height`, `top`, `left` triggers layout recalculation on every frame. Only `transform` and `opacity` are GPU-composited.

```css
/* Bad */
.card:hover { height: 220px; }

/* Good */
.card:hover .cover > img { transform: scale(1.05); }
.card:hover .overlay { opacity: 1; transform: translateY(0); }
```

### Respect prefers-reduced-motion

```css
@media (prefers-reduced-motion: reduce) {
  .card,
  .card-overlay,
  .cover > img {
    transition: none;
  }
  .card:hover {
    transform: none;
  }
}
```

### CSS custom properties — design tokens

Define all design values in `index.css` (or a tokens file). Never hardcode colors, radii, or shadows in component CSS.

```css
/* Define once */
:root {
  --bg: #0c0f14;
  --accent: #2dd4bf;
  --radius: 12px;
  --shadow: 0 4px 20px rgba(0,0,0,0.4);
}

/* Use everywhere */
.card { border-radius: var(--radius); box-shadow: var(--shadow); }
```

---

## File organization

### Keep files short — split at ~300 lines

Long files are hard to review and tend to accumulate unrelated concerns. If a file exceeds ~300 lines, it's doing too much.

Common split patterns:
- One component per file
- Hooks in `hooks/`, components in `components/`, pages in `pages/`
- API client functions in `api.ts`
- Types in `types.ts`
- Constants in `constants/`

### Scratch files

Don't add code to scratch files (`test.py`, `asdasd.py`). They exist for one-off experiments and will be deleted. If you write something useful in a scratch file, move it to a proper module.

---

## Security

### Never commit secrets

```gitignore
# .gitignore
.env
*.key
*_key.txt
credentials.json
```

Store API keys in `.env`. Read them with `os.getenv()` (Python) or `import.meta.env` (Vite). Never hardcode them in source files, even temporarily.

### SQL injection

Always use parameterized queries. Never format values directly into SQL strings.

```python
# Bad — SQL injection
cursor.execute(f"SELECT * FROM folders WHERE title LIKE '%{user_input}%'")

# Good — parameterized
cursor.execute("SELECT * FROM folders WHERE title LIKE ?", (f"%{user_input}%",))
```

### XSS

Don't use `dangerouslySetInnerHTML` unless the content is sanitized HTML from a trusted source. React escapes text by default — don't work around it.
