# Writing an Effective CLAUDE.md

`CLAUDE.md` is the most important file in a Claude Code project. It is loaded into every conversation automatically. A good one turns Claude into a domain expert on your codebase. A bad one produces generic, wrong, or inconsistent output.

---

## Minimum viable structure

```markdown
# CLAUDE.md — Project Name

## What this is
One paragraph. What the project does, who uses it, key tech stack.

## Commands
Shell commands to run the project, build, test, seed, migrate.
Claude will run these — make them exact and copy-pasteable.

## Architecture
File tree with one-line comments. Key entry points. Data flow.

## Key data flow
Numbered steps from input to output. What calls what.

## Database schema (if applicable)
Exact CREATE TABLE statements. Column meanings in comments.

## Conventions
Rules Claude must follow: naming, file length, what goes where.

## Known issues / do not regress
Bugs already fixed. Gotchas. Things that look wrong but are intentional.

## Stop and ask before proceeding if
A short list of decisions that require human judgment.
```

---

## Section-by-section guidance

### "What this is" — orient Claude fast

Write one tight paragraph. Include:
- What the product does (one sentence)
- Who or what produces its data
- The tech stack (framework, language, DB)
- What makes this project unusual or non-obvious

Bad:
> A web app that shows data.

Good:
> Self-hosted manga library browser. Flask indexes a local folder collection (`G:/manga/`) into SQLite and serves a JSON API. React + TypeScript SPA handles browsing and reading. Folders are named `[12345] Title` — the bracketed number is the canonical ID.

### "Commands" — exact, runnable

Include every command someone would need on day one:

```markdown
## Commands
# Start server
python app.py

# Run tests
pytest -x

# Build frontend
cd frontend && npm run build

# Migrate database
python migrate.py --head

# Seed dev data
python seed.py
```

If `flask run` requires an env var, write that. If there are gotchas (e.g., must run from a specific directory), say so.

### "Architecture" — the annotated file tree

Don't just list files. Annotate what each one does:

```markdown
## Architecture
app.py              Entry point — creates Flask app, registers blueprints
config.py           All configurable paths and constants
models.py           MangaDB class — ALL database access lives here
routes/
  api_routes.py     JSON API consumed by the SPA
  static_routes.py  Serves images and the SPA shell
frontend/src/
  App.tsx           Root router — LibraryPage + ReaderPage
  api.ts            Fetch wrappers — one function per endpoint
  types.ts          TypeScript interfaces for all API shapes
```

### "Key data flow" — numbered steps

Describe the main request/response cycles:

```markdown
## Key data flow
1. `python models.py` scans EXTERNAL_DIR, writes to folders.db
2. Client calls GET /api/folders?page=1&items=20
3. api_routes.list_folders() calls MangaDB.get_paginated_folders()
4. React renders FolderCard grid
5. Category changes: POST /api/folders/:id/category → MangaDB.update_category()
   → writes category.txt on disk AND updates DB
```

### "Conventions" — the rules Claude must follow

This section prevents drift. Common rules worth writing down:

```markdown
## Conventions
- All DB access goes through MangaDB in models.py — no raw SQL anywhere else
- Named exports only — no default exports for React components
- CSS custom properties only — never hardcode hex colors or px values in components
- File limit ~300 lines — split if exceeded
- Validate categories with is_valid_category() — never compare against the list inline
- Every interactive element must have 4 states: default, hover, active, focus-visible
```

Write rules that are *specific to your project*. Generic style advice ("write clean code") adds noise.

### "Known issues / do not regress"

This section is critical and often skipped. It records bugs already fixed so they don't come back:

```markdown
## Known issues / do not regress
- `flask run` requires FLASK_APP=app — there is no module-level `app` variable
- `!folderId` returns true for id=0 — use strict `=== null` check for falsy-zero IDs
- Tag search uses a dedicated `tags` column, not `metadata_json LIKE` — the old approach matched image filenames
- nhentai/ (old) and nhentai_api/ (new) both exist — always use nhentai_api
```

### "Stop and ask before proceeding if"

Prevents Claude from making costly decisions autonomously:

```markdown
## Stop and ask before proceeding if
- A new Python or npm dependency is needed
- A change modifies the database schema
- A change alters a public API route signature
- The estimated diff is > 400 LOC or > 8 files
- Something would require a destructive git operation
```

---

## Keeping CLAUDE.md alive

A CLAUDE.md that lags reality is worse than none — Claude will trust it over the code.

- **Update it in the same commit** that changes commands, schema, routes, or layout. Treat it like a test: a PR that breaks it isn't done.
- **Every fixed bug gets a line** in *Known issues / do not regress* the day it's fixed. This is the cheapest regression suite you'll ever write.
- **Every "wait, that's intentional" moment gets a line.** If you had to explain to Claude (or a human) why something that looks wrong is right, write it down.
- **Prune quarterly.** Delete rules nobody enforces, sections about deleted code, and commands that no longer run. Every stale line erodes trust in the rest.
- **Record the honest state, not the aspiration.** If `App.tsx` is 1600 lines against a 300-line rule, write "legacy monolith — extract new UI into components, do not grow it" instead of pretending.

## What NOT to put in CLAUDE.md

- **Generic advice** ("write clean code", "add tests") — noise that dilutes the enforceable rules.
- **Long code samples** — link to the canonical file instead; samples drift.
- **Anything derivable in one glance** — Claude can read `package.json`; don't paste the dependency list.
- **Secrets or absolute local paths** that differ per machine — put those in `.env` and document the *variable name*.
- **Aspirational architecture** that doesn't exist yet — mark future plans clearly as "planned", or Claude will look for files that aren't there.

## Directory-level CLAUDE.md files

For monorepos or projects with distinct halves (e.g. `backend/` + `client/`), the root CLAUDE.md carries the shared picture (what it is, how the halves talk, commands, stop-rules), and a subdirectory CLAUDE.md can carry deep rules for that half only. Claude Code loads the files closest to where it's working. Don't duplicate content between levels — link instead.

## Environment quirks section

If the project runs on Windows, WSL, or any non-default environment, dedicate lines to it. These cost hours when undocumented:

```markdown
## Environment
- Windows 11; shell is PowerShell 5.1 — `&&` does not chain commands, use `;`
- Paths in configs use forward slashes; pathlib handles both
- Ctrl+C propagates to subprocess parents — wrap `subprocess.run` in try/except KeyboardInterrupt
- ffmpeg/ffprobe must be on PATH — scans fail silently on videos without it
```

---

## Common mistakes

**Too vague about constraints.** Writing "use good practices" doesn't help. Write "no raw SQL outside models.py" — that's enforceable.

**Missing the "what this is NOT" section.** If your project has a confusing sibling (`nhentai/` vs `nhentai_api/`), a dead folder (`script_util/`), or scratch files (`test.py`), say so. Otherwise Claude will try to use or edit them.

**Commands that don't actually work.** Test every command in CLAUDE.md before committing. A broken command wastes a whole session debugging the environment.

**No data flow section.** Claude can read individual files. It can't infer how they connect unless you write it down.

**Schema missing from the file.** If Claude doesn't know your DB schema, it will guess — and guess wrong. Paste the actual CREATE TABLE statements.

---

## Template

```markdown
# CLAUDE.md — [Project Name]

## What this is
[One paragraph: product purpose, data source, tech stack, what's unusual]

## Commands
```sh
# [Start / run]
[command]

# [Build]
[command]

# [Test]
[command]

# [Migrate / seed]
[command]
```

## Architecture
```
[annotated file tree]
```

## Key data flow
1. [Step]
2. [Step]
3. [Step]

## Database schema
```sql
[CREATE TABLE statements]
```

## Conventions
- [Rule 1]
- [Rule 2]

## Known issues / do not regress
- [Thing already fixed that must not regress]

## Stop and ask before proceeding if
- [Decision requiring human judgment]
```
