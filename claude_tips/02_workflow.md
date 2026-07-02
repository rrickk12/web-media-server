# Task Workflow

A consistent 5-phase workflow produces better output and catches mistakes before they compound.

---

## The five phases

```
1 · Understand   Read every file that will be touched
2 · Plan         State goal, files, approach, risks — wait for confirmation if large
3 · Build        Small, reviewable chunks using existing patterns
4 · Verify       Run build/tests — never declare done without a green result
5 · Commit       One logical commit per task
```

---

## Phase 1 — Understand

**Read before writing. Always.**

Before touching any file, read:
- The file itself
- Files it imports from or is imported by
- The test file for that module (if it exists)
- Any related route or handler that calls the function you're changing

Never do a partial-read edit ("I can see enough from the first 50 lines"). Bugs in unchanged lines of a touched function are your responsibility.

What to look for:
- Where is the source of truth? (Don't duplicate it)
- What are the existing patterns? (Match them)
- Are there edge cases already handled? (Don't break them)
- Is there a shared helper you should be calling? (Use it)

---

## Phase 2 — Plan

**For any change touching > 3 files or > ~100 LOC, write a plan first.**

A plan has four parts:

```
Goal         One sentence — what changes and why
Files        Explicit list of paths that will be modified
Approach     ≤ 8 bullets — what changes in each file
Risks        What could go wrong, what you're choosing NOT to do
```

**Wait for confirmation before building if the scope is large.**

The plan is a contract. If you discover during build that the plan is wrong, stop and update it before continuing.

Example plan:

```
Goal: Add sort-by-last-updated to the folder list

Files:
  models.py                    — add folder_mtime column, backfill, return in paginate
  routes/api_routes.py         — pass sort param to get_paginated_folders
  frontend/src/types.ts        — add Sort type
  frontend/src/api.ts          — pass sort to listFolders
  frontend/src/hooks/useFolders.ts  — setSort callback, sort in QueryState
  frontend/src/components/FilterBar.tsx  — sort chip UI

Approach:
  - Add folder_mtime REAL column; ALTER TABLE if not exists; backfill via os.path.getmtime()
  - _ORDER_BY dict maps sort key → SQL ORDER BY clause
  - get_paginated_folders returns (rows, total_pages) — signature unchanged
  - Sort chips in FilterBar are immediate (like mode chips), not buffered in draft
  - URL-driven: sort lives in query string so back button works

Risks:
  - Folders with no mtime (deleted from disk) — guard with os.path.exists()
  - NOT doing: full-text search index (out of scope for this task)
```

---

## Phase 3 — Build

**Small, reviewable changes. One concern per edit.**

Rules:
- Use existing patterns. If the codebase uses named exports, use named exports. If it uses a custom hook pattern, use that pattern.
- Don't introduce new abstractions unless the plan said so. Three similar lines is better than a premature abstraction.
- Don't add features, refactor, or clean up nearby code unless explicitly asked. A bug fix is just the bug fix.
- Don't add error handling for things that can't happen. Trust framework guarantees.
- No comments explaining WHAT the code does. Only comments explaining WHY (a hidden constraint, a workaround, a subtle invariant).

**One concern per edit.** If you're fixing a bug and notice something else, note it and come back — don't bundle it.

---

## Phase 4 — Verify

**Never declare done without a green build.**

Minimum verification:
```sh
# Frontend
npm run build         # must be 0 TS errors, 0 warnings that matter

# Backend
python -m pytest      # all tests pass (if tests exist)
python app.py         # server starts without errors
```

If you can't run tests (no test suite), at minimum:
- Check that the file you changed is syntactically valid
- Import it in a scratch script and run it
- Manually trace the data flow for the happy path

Report the result explicitly: "`✓ built in 1.2s`" or "`3 tests passed`". Don't say "it should work".

---

## Phase 5 — Commit

**One logical commit per task.**

Good commit message structure:
```
type(scope): short imperative description

Longer explanation if the WHY is non-obvious.
```

Types: `feat`, `fix`, `refactor`, `chore`, `docs`, `test`

Examples:
```
feat(api): add total_count to paginated folders response
fix(reader): handle folderId=0 without treating it as falsy
chore(hygiene): remove old scraper, delete scratch files, add .env
refactor(card): move category buttons into hover overlay (approach A)
```

**Never commit:**
- `.env` files
- `*.db` database files
- API keys or tokens (even in comments)
- `node_modules/`
- Build output (`dist/`, `__pycache__/`)

---

## Debugging workflow

Bug reports get their own loop — don't jump straight to editing code.

```
1 · Reproduce    Confirm the bug exists and know exactly how to trigger it
2 · Isolate      Narrow to the layer: data? API? state? render? Log/inspect at each boundary
3 · Hypothesize  State the suspected cause in one sentence BEFORE changing code
4 · Fix at root  Fix the cause, not the symptom — no `if (weirdCase) return` patches
5 · Verify       Re-run the reproduction; confirm it no longer triggers
6 · Record       Add a line to CLAUDE.md "Known issues / do not regress"
```

Rules:

- **A fix you can't reproduce is a guess.** If reproduction is impossible (race, environment), say so explicitly and instrument (logs, assertions) instead of patching blind.
- **One hypothesis at a time.** Changing three things and seeing the bug vanish teaches you nothing.
- **If the bug is in data** (bad rows, stale cache), fix the data *and* the code path that produced it — otherwise it comes back.
- **Symptom patches are debt.** `value ?? fallback` sprinkled at the crash site hides the real producer of `null`. Trace upstream.

---

## Verification matrix

Minimum verification by change type — "it compiles" is only the floor:

| Change type | Verify with |
|---|---|
| Pure function / util | Unit test covering the new branch |
| API endpoint | Run server, hit the endpoint (curl/httpx), check response shape AND an error case |
| DB schema / migration | Apply the migration on a copy of a real DB, then roll back if reversible |
| React component | Build passes + render the screen, exercise all interactive states |
| Background job / worker | Trigger it, watch logs to completion, verify the DB rows it should have written |
| CSS / visual | Screenshot at 375 / 768 / 1440, keyboard-focus sweep |
| Config / env change | Restart the process and confirm the setting is actually picked up (log it) |
| Script | Dry-run mode first if it writes anywhere; then a small real run |

---

## When tasks go wrong

**Unexpected state (unfamiliar files, branches, config):** Investigate before deleting. It may be someone else's in-progress work.

**Merge conflicts:** Resolve, don't discard. `git checkout -- .` loses work.

**Failing hook:** Fix the underlying issue. Don't use `--no-verify`.

**Lock file exists:** Find what process holds it. Don't just delete it.

**Build fails mid-refactor:** Revert to green, then re-apply the change in smaller steps.

---

## What size needs a plan?

| Change | Approach |
|--------|----------|
| Fix a typo or rename | Just do it |
| Fix a single bug in one file | Read the file, then fix |
| Add a field to an API response | 2-3 files — read all, then build |
| New feature touching > 3 files | Write a plan, wait for confirmation |
| Schema migration | Always plan — migrations are hard to reverse |
| Refactor across many files | Always plan — easy to introduce regressions |
| Delete a large section of code | Always confirm — deletion is hard to undo |
