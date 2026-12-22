# Design System

Direction: **"scientific instrument."** A calm, warm-neutral canvas with one confident indigo accent. Data
is set in mono and long-form research text in a serif. Motion is used only where it carries meaning.
Source: `frontend/src/app/globals.css`.

## Foundations

| Token group | Values | Notes |
|---|---|---|
| Colour space | OKLCH | Light/dark pairs keep perceptual contrast |
| Canvas | `--background` warm off-white / warm near-black | Never pure white or pure black |
| Accent | `--primary` indigo (hue 274) | The only saturated UI colour; used for actions, focus and the current stage |
| Semantic | `--success`, `--warning`, `--info`, `--destructive` | Status only, never decoration |
| Charts | `--chart-1…5` | Accent-led, perceptually spaced (used from Phase 7) |
| Radius | `--radius` 0.625rem with derived sm…4xl | |
| Type | Geist (UI), Geist Mono (IDs, numbers, eyebrows), Source Serif 4 (headlines, research questions, reports) | `.tabular` for numbers that align |

Utilities: `.bg-grid` (engineering-paper grid behind heroes and empty states), `.mask-fade-b`, `.tabular`.

## Components
- **Primitives:** shadcn/ui (Radix base, Nova preset) in `components/ui`. Regenerate with
  `npx shadcn@latest add <name>`. Local changes: `use-mobile.ts` was rewritten to avoid setting
  state inside an effect; `sidebar.tsx` always renders the desktop sidebar and adds the mobile sheet
  on top (hydration-safe); `shadcn` lives in devDependencies. Re-apply these if you regenerate.
- **Auth UI:** Clerk components use `@clerk/ui/themes` → `shadcn`, so they read the same CSS variables
  (`--primary`, `--card`, `--border`…). No duplicate theme values.
- **Domain components** (`components/research`):

| Component | Purpose |
|---|---|
| `StatusBadge` | Project status, with a dot and a tooltip description (`STATUS_META`) |
| `PipelineRail` | The 8 stages with human checkpoints. State comes only from `current_stage` |
| `ActivityList` | Audit-log timeline. Text is derived from the recorded diff |
| `ProjectCard`, `ProjectActions` | Library card with archive/restore/pause and delete-with-confirmation |
| `ResearchQuestionCard` | Serif question, version badge, revise form, version history |
| `EmptyState`, `ErrorState` | Every list and query has both, plus skeletons while loading |

## Motion
- `motion` (Framer Motion) with the shared `EASE_OUT` curve (`lib/motion.ts`).
- Used for entrance reveals, the status-distribution bar, question-history expansion and the landing
  pipeline pulse.
- `prefers-reduced-motion` is honoured twice: `useReducedMotion()` in components, plus a global CSS
  override.

## Rules
1. Every interactive element does something real. No navigation to unbuilt pages.
2. Every data view has loading, empty and error states.
3. Numbers shown are the API's numbers. Estimates, once they exist (energy, Phase 9), are labelled as estimates.
4. Destructive actions need explicit confirmation that says what is lost and whether it can be undone.
5. Theme: light, dark or system, via `next-themes` (stored per browser).
