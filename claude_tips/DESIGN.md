# DESIGN.md — Visual & Interaction Specification

> Single source of truth for the look, feel, motion, and feel-of-quality of every project in this workspace. Read this before writing any UI code or generating any asset. Referenced by `CODE.md` and `AGENT.md`.

---

## 1. Design Principles

1. **Quiet surfaces, loud moments.** Backgrounds, panels, and chrome stay calm. Energy lives in interactions, transitions, and hero assets (sprites, particles, hero art).
2. **Pixel-perfect, not pixel-busy.** Every element earns its place. If removing it doesn't break the screen, remove it.
3. **Performance is part of the design.** A janky animation is a broken design, regardless of how nice the still frame looks.
4. **Sprites and game art are first-class.** Treat sprite sheets, GIFs, and WebGL canvases as primary content — never crop, never blur, never re-encode lossy.
5. **Modern but timeless.** Avoid trend-of-the-month visuals (heavy glassmorphism stacks, neon-on-neon, AI gradient soup). Aim for a look that survives 3 years.

---

## 2. Visual Language

### 2.1 Color System

Use a **3-layer palette**: Surface → Content → Accent. Every project defines these as CSS custom properties on `:root` and `[data-theme="dark"]`.

```css
:root {
  /* Surface — backgrounds, panels, chrome */
  --surface-0: #0b0d10;   /* app background */
  --surface-1: #14181d;   /* card / panel */
  --surface-2: #1d232a;   /* elevated / hover */
  --surface-3: #2a323c;   /* border, divider */

  /* Content — text, icons */
  --content-strong: #f5f7fa;   /* headings, primary text */
  --content-base:   #c9d1d9;   /* body */
  --content-muted:  #8b949e;   /* secondary, captions */
  --content-faint:  #4d5560;   /* disabled */

  /* Accent — single brand color per project, plus semantic */
  --accent:        #7c5cff;    /* brand — pick ONE */
  --accent-hover:  #9277ff;
  --accent-press:  #6347e8;
  --success:       #3fb950;
  --warning:       #d29922;
  --danger:        #f85149;
}
```

**Rules:**

- **One accent color** per project. No "primary + secondary brand color." Use neutrals for everything else.
- **Contrast minimums:** body text ≥ 4.5:1, large text/UI ≥ 3:1 against its surface. Test with a contrast checker, do not eyeball.
- **No pure black (`#000`) and no pure white (`#fff`)** on screen surfaces — they crush detail and increase eye strain.
- **Game UIs** may layer one tinted overlay (e.g., `rgba(124, 92, 255, 0.06)`) over hero art for legibility — never more than one.

### 2.2 Typography

```css
:root {
  --font-sans: "Inter", "Geist", system-ui, -apple-system, "Segoe UI", sans-serif;
  --font-display: "Space Grotesk", "Inter", system-ui, sans-serif;
  --font-mono: "JetBrains Mono", "Geist Mono", ui-monospace, monospace;
  --font-game: "Press Start 2P", "VT323", monospace; /* opt-in for pixel UIs */
}
```

**Type scale (1.25 ratio, fluid via `clamp`):**

| Token | Size | Use |
|---|---|---|
| `--fs-xs` | `clamp(0.75rem, 0.72rem + 0.15vw, 0.8125rem)` | captions, badges |
| `--fs-sm` | `clamp(0.875rem, 0.84rem + 0.18vw, 0.9375rem)` | secondary body |
| `--fs-base` | `clamp(1rem, 0.96rem + 0.2vw, 1.0625rem)` | body |
| `--fs-lg` | `clamp(1.125rem, 1.07rem + 0.27vw, 1.25rem)` | lead paragraph |
| `--fs-xl` | `clamp(1.5rem, 1.4rem + 0.5vw, 1.875rem)` | h3 |
| `--fs-2xl` | `clamp(2rem, 1.8rem + 1vw, 2.5rem)` | h2 |
| `--fs-3xl` | `clamp(2.5rem, 2.2rem + 1.5vw, 3.5rem)` | h1 / hero |

**Rules:**

- Body line-height `1.6`, headings `1.15–1.25`.
- Maximum line length `66ch` for prose, `45ch` for cards.
- Tracking: headings `-0.02em`, all-caps labels `0.08em`.
- Use `font-variant-numeric: tabular-nums` for any counter, score, or timer.

### 2.3 Spacing & Layout

Use a **4 px base unit** with an 8-step scale:

```css
--space-1: 4px;   --space-2: 8px;   --space-3: 12px;
--space-4: 16px;  --space-5: 24px;  --space-6: 32px;
--space-7: 48px;  --space-8: 64px;
```

- Pad components in multiples of `--space-2` and up.
- Container max-widths: `640 / 768 / 1024 / 1280 / 1536`. Breakpoints match.
- Prefer **CSS Grid** for layouts ≥ 2D, **Flexbox** for 1D, **inline flow** for text.

### 2.4 Radius, Elevation, Borders

```css
--radius-sm: 6px;    /* chips, tags */
--radius-md: 10px;   /* buttons, inputs */
--radius-lg: 16px;   /* cards */
--radius-xl: 24px;   /* modals, hero panels */
--radius-full: 9999px;

--border-1: 1px solid var(--surface-3);

/* Shadows — soft, layered, never a single hard drop shadow */
--shadow-sm: 0 1px 2px rgba(0,0,0,0.20), 0 1px 1px rgba(0,0,0,0.12);
--shadow-md: 0 4px 8px -2px rgba(0,0,0,0.25), 0 2px 4px -2px rgba(0,0,0,0.15);
--shadow-lg: 0 12px 24px -8px rgba(0,0,0,0.35), 0 4px 8px -4px rgba(0,0,0,0.20);
--shadow-glow: 0 0 0 1px var(--accent), 0 0 24px -4px var(--accent);
```

- Cards: `--radius-lg` + `--shadow-md` + `--border-1`.
- Never combine a heavy shadow with a strong border — pick one elevation cue.

---

## 3. Motion & Interaction

### 3.1 Easing & Duration

```css
--ease-out:    cubic-bezier(0.16, 1, 0.3, 1);     /* default for UI enter */
--ease-in:     cubic-bezier(0.7, 0, 0.84, 0);     /* exits */
--ease-spring: cubic-bezier(0.34, 1.56, 0.64, 1); /* playful, game UIs */

--dur-instant: 80ms;   /* hover, focus */
--dur-fast:    160ms;  /* button press, toggle */
--dur-base:    240ms;  /* card hover, modal open */
--dur-slow:    400ms;  /* page transition, hero reveal */
```

### 3.2 Motion Rules

- **Animate only `transform` and `opacity`** in hot paths. Never animate `width`, `height`, `top`, `left`, or `box-shadow` on a 60 fps surface.
- Respect `prefers-reduced-motion: reduce` — collapse to `--dur-instant` and remove parallax/auto-play.
- Every interactive element has 4 states: **default, hover, active, focus-visible**. Disabled is a 5th when applicable.
- **Focus rings are non-negotiable:** `outline: 2px solid var(--accent); outline-offset: 2px;` — never `outline: none` without a visible replacement.

### 3.3 Sprite & Game Animation

- Render sprites with `image-rendering: pixelated;` for pixel art, `crisp-edges` for low-res non-pixel art.
- Use sprite sheets + CSS `steps()` or WebGL — never animated GIFs for gameplay loops (they desync and are uncacheable per-frame).
- Target **60 fps**. If a sprite costs more than 1 ms/frame on a mid-tier laptop, downscale or reduce frame count.
- Pre-decode sprite sheets at load (`img.decode()`) before first paint.

---

## 4. Components — Specs

Every project ships these primitives. Build them once per project, reuse everywhere.

### 4.1 Button

| Variant | Surface | Content | Border |
|---|---|---|---|
| Primary | `--accent` | `--content-strong` | none |
| Secondary | `--surface-2` | `--content-base` | `--border-1` |
| Ghost | transparent | `--content-base` | none, hover adds `--surface-2` |
| Danger | `--danger` | `#fff` | none |

- Height: `36px` (sm), `40px` (md, default), `48px` (lg).
- Padding-inline: `var(--space-4)` (md).
- Transition: `background-color var(--dur-fast) var(--ease-out), transform var(--dur-fast) var(--ease-out)`.
- Active state: `transform: translateY(1px) scale(0.99);`.

### 4.2 Card

- `--surface-1` background, `--radius-lg`, `--border-1`, `--shadow-sm` resting → `--shadow-md` on hover.
- Internal padding `var(--space-5)`.
- Hover: `transform: translateY(-2px)` over `--dur-base`.

### 4.3 Input

- Height `40px`, `--radius-md`, `--surface-1` background, `--border-1`.
- Focus: border becomes `--accent`, plus `box-shadow: 0 0 0 3px color-mix(in oklab, var(--accent) 30%, transparent)`.

### 4.4 Modal / Dialog

- Backdrop: `rgba(0,0,0,0.6)` + `backdrop-filter: blur(8px)`.
- Enter: opacity 0→1 + `scale(0.96)→scale(1)` over `--dur-base` with `--ease-out`.
- Trap focus, restore focus on close, `Esc` to dismiss.

### 4.5 Toast / Notification

- Top-right or bottom-center, max 3 stacked.
- Auto-dismiss `4s` for info, persist for errors until acknowledged.

---

## 5. Imagery & Assets

- **Hero / illustration:** SVG when possible, otherwise WebP (AVIF fallback off — too inconsistent across browsers in 2026).
- **Sprite sheets:** PNG-8 with explicit palette for pixel art; PNG-24 otherwise. One sheet per character/effect, power-of-two dimensions when targeting WebGL.
- **Icons:** Lucide or Phosphor, 1.5 px stroke at 24 px. Never mix icon sets in one project.
- **Photography:** rare in these projects — when used, treat as full-bleed with a `--surface-0` overlay at 40 % to anchor text.

---

## 6. Performance Budgets

Enforced per build. CI should fail when exceeded.

| Metric | Budget |
|---|---|
| LCP (Largest Contentful Paint) | < 1.8 s on mid-tier mobile |
| INP (Interaction to Next Paint) | < 200 ms |
| CLS | < 0.05 |
| JS shipped (gzipped, initial route) | < 150 KB |
| CSS shipped (gzipped) | < 30 KB |
| Total hero image weight | < 200 KB |
| Sustained game frame rate | 60 fps on a 2020 MacBook Air |

**Tactics:**

- Code-split per route; lazy-load anything below the fold.
- `font-display: swap` + preload the one critical font weight.
- Use the `<canvas>` and WebGL contexts directly for game loops — do not animate via React state at 60 fps.
- Decode images off the main thread (`decoding="async"`, `loading="lazy"` except hero).

---

## 7. Accessibility Floor

- WCAG 2.2 AA contrast, focus, and target-size (24×24 minimum, 44×44 preferred for tap).
- Semantic HTML first — `<button>` not `<div onClick>`.
- Every interactive element reachable and operable by keyboard.
- `aria-live="polite"` for score updates and async results in games.
- Test with VoiceOver (mac) at least once before declaring a UI done.

---

## 8. Project Kickoff Checklist

Before writing UI code:

1. Pick the one accent color and paste it into the palette above.
2. Decide pixel-game vs. modern-app typography (`--font-game` opt-in?).
3. Define the hero asset: is it a sprite, a WebGL scene, an illustration, or typography?
4. Confirm performance budget targets given the device class.
5. Sketch the three primary screens (or game states) before opening the editor.
