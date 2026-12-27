# Design System

Direction: **"night glass"** (2026-12-26, from the researcher's reference). A near-black sky lit by a blue
spotlight from above; panels are frosted glass with darker inner tiles; progress glows azure. Amber stays
reserved for **human checkpoints**. Dark is the default theme (`storageKey` `researchos-theme`); a matching
daylight theme remains available from the theme toggle. Earlier looks: tag `frontend-v1-before-redesign`
(original) and the git stash "cyanotype redesign (2026-12-26)". Source: `frontend/src/app/globals.css`.

## Foundations

| Token | Dark (default) | Light | Role |
|---|---|---|---|
| `--background` | `#05080D` night sky | `#EEF3F8` | Canvas, painted on `html` |
| `--card` | `#0D1624` (glass at 72%) | `#FFFFFF` | Panels |
| `--muted` | `#0A121E` | `#E8EEF5` | Inner tiles |
| `--foreground` / `--muted-foreground` | `#E8EEF6` / `#8D9AAC` | `#0D1726` / `#556275` | Text |
| `--primary` | `#3D9BFF` azure | `#1F74D6` | Actions, progress, focus |
| `--glow` | `61 155 255` | `31 116 214` | RGB triplet for glows (`rgb(var(--glow) / a)`) |
| `--stamp` / `--stamp-ink` / `--stamp-wash` | `#F2B45A` / `#F6CD8B` / amber 12% | `#B7791F` / `#7A4E0A` / `#FBF1DE` | Human checkpoints only |
| `--border` | blue-white 11% | navy 11% | Hairlines on glass |

Radius `--radius` 0.875rem; cards `rounded-2xl`, hero panels `rounded-[22px]`.

## Type
- **Urbanist** for the interface and headlines (`font-sans`, `.font-display`: weight 500, tracking
  −0.025em, leading 1.02).
- **Newsreader** for research prose: research questions, report title and text (`font-serif`).
- **Geist Mono** for code only. Labels are sentence case; no all-caps.

## Surfaces and effects (Tailwind `@utility`, so variants work)
| Utility | What it is |
|---|---|
| `glass` | Frosted panel: card colour at 72%, 18 px backdrop blur, lit top edge, hairline, soft drop shadow. `Card` uses it, so every card in the app is glass |
| `tile` | Darker inset surface inside a glass panel |
| `glow-fill` | Azure gradient with a glow: progress bars, the pipeline spine, card stage bars |
| `glow-ring` | Azure halo that keeps the glass edge light: hovered or selected panels |

The sky is two fixed layers behind all content (`body::before`: spotlight and beam; `body::after`, dark
only: film grain and faint stars). The app shell (`sidebar-wrapper`, `sidebar-inset`) is translucent in
the dark theme so the light shows through; the mobile drawer stays opaque.

## Motion (all respect `prefers-reduced-motion`)
- The spotlight breathes slowly (9 s); stars twinkle (7 s).
- Landing run record: the stage bar fills, the spine draws and the stages appear in order; a sparkle
  twinkles on the card edge.
- Landing panels rise in as they scroll into view (CSS scroll timeline; browsers without it simply
  show them).
- App pages rise in once per navigation; progress bars ease to their value; the current pipeline stage
  pulses; buttons and hovered cards gain glow.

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
- Used for the landing run record, the status-distribution bar and question-history expansion.
- `prefers-reduced-motion` is honoured twice: `useReducedMotion()` in components, plus a global CSS
  override.

## Rules
1. Every interactive element does something real. No navigation to unbuilt pages.
2. Every data view has loading, empty and error states.
3. Numbers shown are the API's numbers. Estimates, once they exist (energy, Phase 9), are labelled as estimates.
4. Destructive actions need explicit confirmation that says what is lost and whether it can be undone.
5. Theme: light, dark or system, via `next-themes` (stored per browser).
