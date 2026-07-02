# Claude Code — Project Setup & Design Walkthrough

Lessons from building real projects with Claude Code. This folder is a **reusable playbook**: copy it (or the relevant parts) into any new project and follow the walkthrough below.

---

## The three-document system

Every serious project carries three documents at its root. Each answers a different question:

| Document | Question it answers | Template here |
|---|---|---|
| `CLAUDE.md` | *How do I work in **this repo**?* — commands, architecture, data flow, rules, gotchas | [GENERIC_PROJECT_CLAUDE.md](GENERIC_PROJECT_CLAUDE.md) (Flask example) · the repo-root [`CLAUDE.md`](../CLAUDE.md) (live FastAPI example) |
| `DESIGN.md` | *How should it **look and feel**?* — tokens, motion, components, budgets, a11y | [DESIGN.md](DESIGN.md) |
| `CODE.md` | *How should the **code be structured**?* — stack tiers, layout, quality gates, testing | [CODE.md](CODE.md) |

[CLAUDE.md](CLAUDE.md) in this folder is the **agent operating manual** — the workflow contract that binds the other two together (plan → build → verify → document). It is project-agnostic; drop it next to the specs.

---

## File map & reading order

Read in this order when onboarding to the system:

| # | File | What it covers |
|---|------|----------------|
| 1 | [01_claude_md.md](01_claude_md.md) | How to write an effective `CLAUDE.md` — the single most important file. Structure, section-by-section guidance, maintenance, anti-patterns |
| 2 | [02_workflow.md](02_workflow.md) | Task phases: Understand → Plan → Build → Verify → Commit. Plus debugging workflow and a verification matrix |
| 3 | [03_conventions.md](03_conventions.md) | Code rules by language — Python, TypeScript/React, security, file organization |
| 4 | [04_architecture.md](04_architecture.md) | Project structure, data flow, API design, DB patterns, long-running script patterns |
| 5 | [05_fastapi_async_patterns.md](05_fastapi_async_patterns.md) | Async backend patterns: FastAPI + SQLModel, DB-backed job queues, background workers, two-phase ingestion |
| 6 | [DESIGN.md](DESIGN.md) | Full visual spec: color system, typography, spacing, motion, component specs, perf budgets, a11y floor |
| 7 | [CODE.md](CODE.md) | Full engineering spec: stack tiers A/B/C, repo layout, TS config, state rules, quality gates |
| 8 | [CLAUDE.md](CLAUDE.md) | The agent operating manual — prime directives, phase workflow, UI/code protocols, stop conditions |
| 9 | [GENERIC_PROJECT_CLAUDE.md](GENERIC_PROJECT_CLAUDE.md) | Ready-to-copy `CLAUDE.md` template for a Flask + React + SQLite project |

---

## Walkthrough — starting a new project

Follow these steps **in order, before writing feature code**. Each step is cheap; skipping one costs a debugging session later.

### Step 0 — Decide the tier

Pick the lightest stack that fits (details in [CODE.md §2](CODE.md)):

| Tier | Project shape | Stack sketch |
|---|---|---|
| **A** | Minigame, demo, single-page toy | Vite + vanilla TS, Canvas/WebGL, plain CSS tokens |
| **B** | App with routes, forms, persistence | Vite + React + TanStack Query + Zustand + Tailwind |
| **C** | Full app with backend | Tier B frontend + FastAPI/Hono + SQLite + typed data layer |

If in doubt, pick the lower tier — upgrading later is easier than carrying unused machinery.

### Step 1 — Write the spec files

1. Copy `DESIGN.md`, `CODE.md`, and the agent `CLAUDE.md` from this folder into the repo root.
2. Pick **one accent color** and paste it into the palette (`DESIGN.md §2.1`).
3. Decide typography: pixel-game (`--font-game`) or modern app.

### Step 2 — Write the project `CLAUDE.md`

Use [GENERIC_PROJECT_CLAUDE.md](GENERIC_PROJECT_CLAUDE.md) as the skeleton and [01_claude_md.md](01_claude_md.md) as the manual. Minimum content on day one:

- What the project is (one paragraph)
- Exact runnable commands (test each one)
- Planned folder layout
- "Stop and ask before proceeding if" rules

You will grow the *Known issues*, *Data flow*, and *Schema* sections as the code appears — but the skeleton exists from commit one.

### Step 3 — Hygiene before code

- [ ] `.gitignore` — DB files, `.env`, `node_modules/`, build output, logs, `__pycache__/`
- [ ] `.env.example` committed, real `.env` gitignored
- [ ] Decide where runtime artifacts live (`var/`, `logs/`) and gitignore them
- [ ] `README.md` with the one-sentence description and run commands

### Step 4 — Scaffold with tokens first

For UI projects: generate `src/styles/tokens.css` from `DESIGN.md §2` *before* the first component. Every component then consumes tokens; nothing hardcodes hex/px. Build the five primitives (`Button`, `Card`, `Input`, `Dialog`, `Toast`) before any screen.

For backend projects: settings module first (see [05_fastapi_async_patterns.md](05_fastapi_async_patterns.md)), then the data layer, then routes. Never the other way around.

### Step 5 — Wire the quality gates

Typecheck, lint, tests, build — runnable from day one, even if the test suite has one test. A gate added later is a gate that finds a backlog of violations.

### Step 6 — First commit

Two commits: `chore: scaffold` then `chore: tokens + primitives` (UI) or `chore: settings + data layer` (backend). Start green.

---

## Walkthrough — dropping Claude into an existing project

1. **Explore before writing.** Map the entry points, the data layer, the config source, and the build commands.
2. **Write `CLAUDE.md` from what you found** — including what is *legacy* or *scratch* (dead folders, empty entry-point files, oversized monoliths). Claude will otherwise try to use or edit them.
3. **Record the current state honestly.** If a file is 2000 lines against a 300-line rule, write "legacy monolith — extract, don't extend" rather than pretending the rule was followed.
4. **Add the do-not-regress list** from git history and known bug fixes.
5. Only then start changing code.

---

## Decision quick-reference

| Situation | Rule | Where |
|---|---|---|
| Change touches > 3 files or > ~100 LOC | Write a plan first, wait for confirmation | [02_workflow.md](02_workflow.md) |
| Need a new dependency | Stop and ask | agent [CLAUDE.md §7](CLAUDE.md) |
| Schema change | Always plan; use a real migration | [02_workflow.md](02_workflow.md), [05](05_fastapi_async_patterns.md) |
| Same constant needed in two files | Extract to one canonical module | [03_conventions.md](03_conventions.md) |
| Filtering on a value inside a JSON blob | Extract to an indexed column | [04_architecture.md](04_architecture.md) |
| Operation takes > a few seconds | DB-backed job + polling, or a worker queue | [05_fastapi_async_patterns.md](05_fastapi_async_patterns.md) |
| Script runs > 5 minutes | Checkpoint/resume pattern | [04_architecture.md](04_architecture.md) |
| Animating anything | `transform`/`opacity` only, respect reduced-motion | [DESIGN.md §3](DESIGN.md) |
| File exceeds ~300 lines | Split it (or mark it legacy and extract from it) | [03_conventions.md](03_conventions.md) |

---

## Golden rules (the ones that pay for everything else)

1. **The quality of `CLAUDE.md` directly determines the quality of Claude's output.** Spend time on it; keep it true.
2. **One source of truth per concern** — tokens, config, constants, DB access each live in exactly one place.
3. **Read before writing.** Whole files, not first-50-lines.
4. **Never declare done without a green build.** "It should work" is not a verification.
5. **Validate at the boundary, trust everywhere else.**
6. **Design tokens or nothing** — a hardcoded `#hex` in a component is a bug even when it looks right.
7. **Record every fixed bug** in the do-not-regress list the same day it's fixed.
