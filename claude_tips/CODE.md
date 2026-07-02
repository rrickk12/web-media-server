# CODE.md — Engineering Specification

> How code is structured, written, tested, and shipped in this workspace. Pairs with `DESIGN.md` (visuals) and is enforced by `AGENT.md` (workflow). Targets modern browser-based apps, minigames, and interactive web experiences.

---

## 1. Engineering Principles

1. **Small, sharp, typed.** Prefer 200 lines of clear TypeScript over 50 lines of clever JS.
2. **The browser is the runtime.** Optimize for cold load, frame time, and memory — not for developer cleverness.
3. **No silent failures.** Every async path has explicit error handling; every game loop has a watchdog.
4. **Boring stack, interesting product.** Use the smallest, most-stable tools that ship the feature. Add a dependency only when it removes a clear class of bugs.
5. **One source of truth per concern.** State, theme, types, and assets live in exactly one place.

---

## 2. Default Stack

Choose the lightest tier that fits the project.

### Tier A — Minigame / interactive demo / single-page experience

- **Vite** + **TypeScript** (`strict: true`).
- **Vanilla TS** or **lit-html** for DOM. No React unless state complexity demands it.
- **Canvas2D** or **WebGL2** (via `regl` or hand-rolled) for the game surface.
- **Zustand** or a tiny custom store if cross-component state is needed.
- **CSS** with custom properties from `DESIGN.md`. No CSS-in-JS.

### Tier B — App with several routes, forms, persistence

- **Vite + React 18+** with **TypeScript strict**.
- **TanStack Router** (file-based) or **React Router 6**.
- **TanStack Query** for any server state.
- **Zustand** for client state. No Redux.
- **Tailwind CSS** configured against the `DESIGN.md` tokens, OR plain CSS Modules — pick one per project, never mix.
- **Radix UI** primitives for menus, dialogs, tooltips (accessibility done right, unstyled).

### Tier C — Full app with backend

- Frontend = Tier B.
- **Hono** or **Fastify** on Node 22, or **Cloudflare Workers** for edge.
- **SQLite** (`better-sqlite3` locally, **Turso/libSQL** in prod) for almost everything. Reach for Postgres only when concurrent writes demand it.
- **Drizzle ORM** for typed queries.
- **Zod** for every external boundary (HTTP, env, localStorage payloads).

### Forbidden by default

- Class components in React.
- Default exports for components (named exports only — better refactors, better DX).
- `any` in TypeScript without a `// eslint-disable-next-line` comment justifying it.
- Adding a UI library (MUI, Chakra, Ant) when 5 Radix primitives + 200 lines of CSS would do.
- Animating layout properties at 60 fps (see `DESIGN.md` §3.2).

---

## 3. Repository Layout

```
project/
├── README.md
├── DESIGN.md              # symlink or copy from workspace root
├── CODE.md                # symlink or copy
├── CLAUDE.md              # → AGENT.md, project-specific overrides
├── package.json
├── tsconfig.json
├── vite.config.ts
├── index.html
├── public/
│   └── assets/            # sprites, audio, fonts — versioned, immutable
├── src/
│   ├── main.tsx           # entry
│   ├── app/               # routes / top-level screens
│   ├── components/        # reusable, presentational
│   │   ├── ui/            # primitives (Button, Card, Input…)
│   │   └── game/          # sprite, canvas, hud
│   ├── features/          # vertical slices: one folder per feature
│   ├── lib/               # framework-agnostic utilities
│   ├── hooks/             # React hooks (Tier B/C only)
│   ├── store/             # Zustand stores
│   ├── styles/
│   │   ├── tokens.css     # ← generated from DESIGN.md
│   │   └── globals.css
│   └── types/             # shared types, branded primitives
└── tests/
    ├── unit/
    └── e2e/               # Playwright
```

**Rules:**

- A file does one thing. If it exceeds **300 lines**, split it.
- A folder of >12 files needs an `index.ts` barrel only when it's a public API (e.g., `components/ui/`).
- Tests live next to source as `*.test.ts` OR in `tests/` — pick one per project.

---

## 4. TypeScript Configuration

```jsonc
{
  "compilerOptions": {
    "target": "ES2022",
    "module": "ESNext",
    "moduleResolution": "Bundler",
    "strict": true,
    "noUncheckedIndexedAccess": true,
    "noImplicitOverride": true,
    "noFallthroughCasesInSwitch": true,
    "exactOptionalPropertyTypes": true,
    "isolatedModules": true,
    "verbatimModuleSyntax": true,
    "skipLibCheck": true,
    "jsx": "react-jsx",
    "paths": { "@/*": ["./src/*"] }
  }
}
```

- **Branded types** for IDs: `type UserId = string & { __brand: "UserId" };`.
- Prefer `type` over `interface` except when declaration merging is needed.
- No enums — use `as const` objects.

---

## 5. State, Data, and Effects

### React (Tier B/C)

- **Local first.** `useState` until two components need it, then lift; lift twice → move to Zustand.
- **Server state ≠ client state.** Never store fetched data in `useState`. Use TanStack Query.
- **Derive, don't sync.** No `useEffect` to mirror props into state. No `useEffect` to call setState based on other state — compute it during render or with `useMemo`.
- `useEffect` is for subscriptions, DOM imperative APIs, and external systems. If it's not one of those, it's probably a bug.

### Game loop

```ts
let last = performance.now();
const FRAME_BUDGET_MS = 16.6;

function tick(now: number) {
  const dt = Math.min((now - last) / 1000, 0.05); // clamp big pauses
  last = now;

  update(dt);     // pure logic, no DOM reads/writes
  render();       // DOM/canvas writes only

  if (performance.now() - now > FRAME_BUDGET_MS) {
    console.debug("frame over budget", performance.now() - now);
  }
  requestAnimationFrame(tick);
}
requestAnimationFrame(tick);
```

- Decouple update from render. Update with a fixed timestep when physics is involved.
- Pause the loop on `document.visibilitychange` → hidden.
- Never `setState` inside the render half of the loop in React — write to a `useRef` or canvas directly.

---

## 6. Performance Patterns

### Asset loading

- Preload critical assets (hero font, hero sprite, first-screen image) via `<link rel="preload">`.
- `img.decode()` before inserting sprite atlases into the DOM/WebGL texture.
- Use `IntersectionObserver` for lazy below-the-fold work — never scroll listeners.

### Rendering

- Memoize expensive component trees with `React.memo` only after measuring. Pre-emptive memoization is a tax on readability.
- Use `useDeferredValue` and `useTransition` for non-urgent state updates (filter inputs, large list rerenders).
- Virtualize lists > 100 items (TanStack Virtual).

### Bundles

- Inspect with `vite-bundle-visualizer` every PR that adds a dep.
- Tree-shake aggressively — verify icon imports are per-icon (`import { X } from "lucide-react"` is fine; barrel imports from large libs are not).
- Code-split routes and modals (`React.lazy`).

### Web workers

- Pathfinding, image decoding loops, JSON parsing > 1 MB, and physics belong in workers. Use **Comlink** to keep the API ergonomic.

---

## 7. Styling Rules

- Read tokens from `src/styles/tokens.css`, never hard-code colors or spacing in components.
- Tailwind config (when used) extends, never overrides, those tokens:
  ```ts
  // tailwind.config.ts
  theme: {
    extend: {
      colors: { accent: "var(--accent)", ... },
      borderRadius: { md: "var(--radius-md)" },
    }
  }
  ```
- One stylesheet per component when using CSS Modules; co-locate as `Button.module.css`.
- Global CSS is for resets, tokens, and `@font-face` only.

---

## 8. Quality Gates

A change is not "done" until all of these pass locally and in CI:

| Gate | Tool | Threshold |
|---|---|---|
| Type check | `tsc --noEmit` | 0 errors |
| Lint | ESLint (`@typescript-eslint`, `react-hooks`, `jsx-a11y`) | 0 errors, 0 warnings |
| Format | Prettier | no diff |
| Unit tests | Vitest | green, coverage ≥ 70 % on `lib/` and `features/` |
| E2E happy paths | Playwright | green on Chromium + WebKit |
| Bundle size | `size-limit` | under budget from `DESIGN.md` §6 |
| Lighthouse (CI) | `lhci` | Perf ≥ 90, A11y ≥ 95, Best Practices ≥ 95 |

### Mandatory ESLint rules

- `@typescript-eslint/no-explicit-any`: error
- `@typescript-eslint/no-floating-promises`: error
- `react-hooks/exhaustive-deps`: error
- `jsx-a11y/no-static-element-interactions`: error
- `import/no-cycle`: error

---

## 9. Testing Strategy

- **Unit:** pure functions in `lib/`, reducers, selectors, game logic. Fast, no DOM.
- **Component:** Vitest + Testing Library for primitives and key features. Test behavior, not implementation.
- **E2E:** Playwright covering the three critical user journeys per project. Run on every PR.
- **Visual regression:** Playwright screenshots on key screens at 3 viewports (`375 / 768 / 1440`). Update intentionally, never blindly.
- **No tests for animation timing** — fragile. Test the end state, not the in-between frames.

---

## 10. Error Handling & Observability

- A top-level **Error Boundary** in React with a designed fallback (matches `DESIGN.md`, not the default white screen).
- `window.addEventListener("unhandledrejection", …)` and `error` → log + user-visible toast.
- Game loop watchdog: if 5 consecutive frames exceed 50 ms, log a perf incident and offer a "reduce effects" mode.
- For Tier C: structured JSON logs server-side, request IDs propagated to the client for support.

---

## 11. Security & Privacy Defaults

- Strict CSP from day one. `default-src 'self'`; explicit allowlists for fonts, images, analytics.
- `Permissions-Policy: camera=(), microphone=(), geolocation=()` unless the feature actually uses it.
- Validate every external input with Zod — including `localStorage` reads and `postMessage` events.
- No PII in localStorage unencrypted. No third-party scripts without an explicit decision recorded in the README.

---

## 12. Documentation Per Project

Every project's `README.md` answers, in this order:

1. What it is (one sentence).
2. How to run it (`pnpm i && pnpm dev`).
3. The three primary user journeys.
4. Architecture diagram (ASCII is fine) of the data flow.
5. Where the perf-sensitive code lives and how it's tested.
6. Open trade-offs and known limits.

Update README in the same PR that changes behavior. A README that lags reality is worse than no README.

---

## 13. Pull Request Checklist

Paste at the top of every PR:

```
- [ ] Types pass (`pnpm typecheck`)
- [ ] Lints pass (`pnpm lint`)
- [ ] Unit + E2E green
- [ ] Bundle size within budget
- [ ] Lighthouse run locally on the changed route
- [ ] DESIGN.md tokens used; no hard-coded colors/spacing
- [ ] Reduced-motion path verified
- [ ] Keyboard + screen reader sweep on touched UI
- [ ] README updated if behavior changed
```
