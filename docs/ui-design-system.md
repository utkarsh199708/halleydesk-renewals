# Ria Renewals: UI design system

Handoff spec for the design-led pass. Two coordinated themes, one token system.

- **Operations console** (`/console`): dark, dense, quiet. Built for a broker's ops team on a laptop.
- **Owner's phone** (`/phone`): light, consumer-grade chat. Built to feel like the channel the owner already uses.
- **Split demo stage** (`/`): dark cockpit with a light phone surface inside it. The contrast is deliberate.
- **Login** (`/login`): dark, one card, no decoration.
- **Payment** (`/pay/...`): light, one card, stand-in for the platform's payment page.

This document is the source of truth for tokens, measurements, component states, copy and behaviour. `web/css/base.css` implements the foundations and shared primitives. Page layout lives in page CSS. Do not invent new colours, sizes or radii: use the tokens.

---

## 1. Direction

The product should read as a measured operations tool and a calm customer chat, not as a demo skin. Restraint is the feature: a small palette, a strict 4px grid, hairline borders, one accent, numbers that line up, and states that explain themselves.

### Principles

1. **One accent, earned.** Accent is for selection, progress, links, focus and the primary action on the phone. It is never decoration. Status colour appears only on status (ok, warning, danger, info).
2. **Hierarchy before colour.** Size, weight, spacing and hairlines carry hierarchy. If a screen needs colour to explain its structure, it is wrong.
3. **Density is a design decision.** Console controls are 28-32px, rows 34px, body 13px. Phone controls are 40-44px, body 15px. Do not mix the two densities.
4. **Hairlines, not boxes.** One-pixel borders separate surfaces. Cards are flat. Shadows belong only to overlays that float above the page.
5. **Every state is designed.** Default, hover, focus-visible, active, disabled, loading, empty, error and reduced-motion are part of the component, not an afterthought.
6. **Motion explains, never decorates.** 120-200ms, ease-out, no loops except a typing indicator and a skeleton pulse. Nothing moves on a polling refresh unless the value changed.
7. **Numbers are evidence.** Tables, metrics, clocks and timestamps use tabular numerals. Durations, money, percentages and dates follow one format everywhere.
8. **The demo is honest.** The banner, the six modes, "sample history" and "entered by you, not measured" are part of the interface. Never hide or truncate them.

### Professional, not vibe coded: do and do not

| Do | Do not |
|---|---|
| Use the tokens. `var(--surface-1)`, `var(--space-4)`, `var(--radius-sm)`. | Hard-code a hex, a 13.5px font, a 7px gap or a 0.3 opacity "because it looked right". |
| Keep cards flat: 1px `var(--line)`, radius 8, no shadow. | Stack shadows, gradients, glass, blur, glow, neon, noise or "depth" layers. |
| Use 4/6/8px radii. Badges 4, controls 6, surfaces 8. | Pill everything. No 999px chips, no 20px cards. |
| One primary button per panel. Everything else secondary, ghost or a link. | Three filled buttons in one row, or an accent on every icon. |
| Use status colour only on a badge, notice or state dot, with a word beside it. | Red text for emphasis, green for "good", amber for "look here". |
| Left-align reading text and table data. Centre only empty states and the banner. | Centre paragraphs in panels, or centre numeric columns. |
| Keep body copy at 13/20 (console) or 15/22 (phone), notes at 12/18, meta at 11/16. | Headings over 32px, body under 11px, uppercase sentences. |
| Use sentence case: "Send reminder", "No conversation needs a person right now." | Title Case Everywhere, exclamation marks, emoji, slang, "Oops". |
| Show a loading state only after 150ms, and a skeleton only on first paint. | A spinner on every 2-second poll, or a layout that jumps when data arrives. |
| Truncate only single-line table cells, with the full value in `title` or the drawer. | Truncate the six modes, the banner, consent reasons or error text. |
| Animate opacity and a 4-8px translate, 120-200ms. | Bounce, spring, parallax, pulsing glow, animated gradients, count-ups on every refresh. |
| Make focus visible on every interactive element, including table rows and summaries. | Remove outlines, or rely on hover-only affordances. |
| Use a real empty state: one title, one sentence, one action. | A blank panel, a naked "No data", or an illustration. |

**Panel and element maximums**

| Element | Maximum |
|---|---|
| Console content column | 1280px (main padding 24px) |
| Console panel | 100% of its grid column; min-width 360px in a two-column grid |
| Console sidebar | 240px; compact top bar 56px |
| Renewal drawer | 480px; full width below 640px container |
| Chat thread, standalone | 720px wide |
| Phone device surface in the split | 430px wide, 8px radius |
| Chat bubble | `min(84%, 420px)`; owner `min(80%, 360px)` |
| Composer / login / payment card | 720 / 400 / 420px |
| Toast | 360px |
| Reading line | 72ch for notes; 44ch for empty-state text |
| Body copy | No paragraph in a panel longer than 2 lines at 13px |
| Headings | 32px max, only the TAT metric; panel titles 16px |
| Accent coverage | Under ~10% of the viewport |

---

## 2. Foundations

### 2.1 Theme scopes

- `:root` (and `.theme-dark`) is the **dark theme**. It is the default: console, login, split stage.
- `.theme-light` on `<body>` is the **light theme**: phone page and, conceptually, the payment page (which carries its own inline CSS).
- Set `color-scheme: dark` / `light` in each scope so native selects, scrollbars and form controls match.
- Page CSS must never redefine a colour token. If a new semantic colour is needed, add it to `base.css` in both scopes.
- `html.embedded` (set by `web/js/api.js` inside the split iframes) hides the page's own `.demo-banner` and sets `--banner-height: 0px`. The split shell owns the single banner.

### 2.2 Colour tokens

Canonical token names are in `base.css`. Values below are exact. Legacy aliases (`--surface`, `--muted`, `--navy`, `--navy-bg`, `--hover`, `--focus`, `--shadow-pop`) exist for the current page CSS during migration; new code uses the canonical names.

#### Dark theme (default): `:root`, `.theme-dark`

| Token | Value | Use |
|---|---|---|
| `--bg` | `#0A0C0F` | Page canvas |
| `--surface-1` | `#101318` | Panels, cards, sidebar fields, drawer |
| `--surface-2` | `#15191F` | Raised rows, table header, secondary buttons |
| `--surface-3` | `#1B2028` | Hover, pressed, chip background, skeletons |
| `--surface-inset` | `#0C0F13` | Inputs, code blocks, wells |
| `--sidebar-bg` | `#0D1014` | Console sidebar |
| `--stage-bg` | `#07090C` | Split shell backdrop |
| `--stage-phone-bg` | `#E9EBEF` | Light stage around the phone in the split |
| `--stage-phone-line` | `#D8DEE7` | Border of the phone device surface |
| `--line` | `#232A33` | Hairline borders, table rules |
| `--line-strong` | `#343D4A` | Control borders, dividers that need weight |
| `--line-hover` | `#46505E` | Hover border |
| `--ink` | `#ECEEF2` | Primary text |
| `--ink-soft` | `#C4CAD3` | Secondary text, labels |
| `--ink-muted` | `#929CAA` | Meta, notes, placeholders, timestamps |
| `--ink-disabled` | `#5C6572` | Disabled text only |
| `--accent` | `#9DB2FF` | Links, selection, progress, focus |
| `--accent-hover` | `#B7C6FF` | Accent hover |
| `--accent-active` | `#8CA4FF` | Accent pressed |
| `--accent-weak` | `#1B2340` | Active nav, selected rows, progress track tint |
| `--accent-weak-ink` | `#C9D4FF` | Text on `--accent-weak` |
| `--on-accent` | `#0A0C0F` | Text/icon on accent fill |
| `--focus-ring` | `#B7C6FF` | Focus outline |
| `--primary-bg` | `#F1F3F6` | Primary button fill (console) |
| `--primary-bg-hover` | `#FFFFFF` | Primary hover |
| `--primary-bg-active` | `#E3E7ED` | Primary pressed |
| `--primary-ink` | `#0A0C0F` | Primary button text |
| `--field-bg` | `#0C0F13` | Input fill |
| `--field-border` | `#343D4A` | Input border |
| `--field-border-hover` | `#46505E` | Input hover border |
| `--ok` / `--ok-bg` / `--ok-line` | `#5ED6A0` / `#0D2A1E` / `#1D4B36` | Status ok |
| `--warn` / `--warn-bg` / `--warn-line` | `#F0C56B` / `#2A2110` / `#4A3A17` | Status warning |
| `--danger` / `--danger-bg` / `--danger-line` | `#FF9189` / `#2E1717` / `#5A2926` | Status danger |
| `--info` / `--info-bg` / `--info-line` | `#8FC0FF` / `#12233B` / `#24415F` | Status info |
| `--bubble-in` / `--bubble-in-line` | `#161B21` / `#242C36` | Assistant bubble |
| `--bubble-out` / `--bubble-out-line` | `#1E2A47` / `#2C3A5E` | Owner bubble in the console drawer |
| `--bubble-ink` / `--bubble-meta` | `#ECEEF2` / `#929CAA` | Bubble text and time |
| `--chat-bg` | `#0A0C0F` | Chat canvas (console detail) |
| `--overlay` | `rgba(3, 5, 8, 0.62)` | Drawer/sheet scrim |
| `--shadow-overlay` | `0 18px 48px rgba(0, 0, 0, 0.55)` | Drawer, toast |
| `--shadow-sheet` | `0 -12px 32px rgba(0, 0, 0, 0.5)` | Bottom sheet |
| `--banner-bg` / `--banner-ink` / `--banner-line` | `#0E1116` / `#AEB8C5` / `#232A33` | Demo banner |
| `--scrollbar-thumb` | `#343D4A` | Scrollbars |
| `--mark-bg` | `#F1F3F6` | Tile behind the brand mark on dark |
| `--avatar-bg` | `#F1F3F6` | Phone avatar tile |

#### Light theme: `.theme-light`

| Token | Value | Use |
|---|---|---|
| `--bg` | `#F3F5F7` | Page canvas |
| `--surface-1` | `#FFFFFF` | Panels, header, composer, sheet |
| `--surface-2` | `#F8F9FB` | Raised rows, secondary buttons |
| `--surface-3` | `#EEF1F5` | Hover, chips, skeletons |
| `--surface-inset` | `#F5F7FA` | Inputs, code blocks |
| `--sidebar-bg` | `#FFFFFF` | Any side surface |
| `--stage-bg` | `#E9EBEF` | Stage behind a device |
| `--stage-phone-bg` | `#E9EBEF` | Split phone stage |
| `--stage-phone-line` | `#D8DEE7` | Device border |
| `--line` | `#E3E7ED` | Hairlines |
| `--line-strong` | `#CBD3DE` | Control borders |
| `--line-hover` | `#AEB8C6` | Hover border |
| `--ink` | `#141920` | Primary text |
| `--ink-soft` | `#39424F` | Secondary text |
| `--ink-muted` | `#5D6877` | Meta, notes, placeholders |
| `--ink-disabled` | `#9AA4B1` | Disabled text |
| `--accent` | `#2E4FD7` | Links, selection, primary action on phone |
| `--accent-hover` | `#2441B8` | Accent hover |
| `--accent-active` | `#1D369B` | Accent pressed |
| `--accent-weak` | `#EAEEFC` | Active nav, selected rows, chips |
| `--accent-weak-ink` | `#243FAE` | Text on accent weak |
| `--on-accent` | `#FFFFFF` | Text/icon on accent fill |
| `--focus-ring` | `#141920` | Focus outline (ink, works on accent fill) |
| `--primary-bg` | `#2E4FD7` | Primary button fill (phone/login/payment) |
| `--primary-bg-hover` | `#2441B8` | Primary hover |
| `--primary-bg-active` | `#1D369B` | Primary pressed |
| `--primary-ink` | `#FFFFFF` | Primary button text |
| `--field-bg` | `#FFFFFF` | Input fill |
| `--field-border` | `#CBD3DE` | Input border |
| `--field-border-hover` | `#AEB8C6` | Input hover |
| `--ok` / `--ok-bg` / `--ok-line` | `#1B6E45` / `#E6F5EC` / `#BFE3CE` | Status ok |
| `--warn` / `--warn-bg` / `--warn-line` | `#7A4E00` / `#FFF3D1` / `#EBD49B` | Status warning |
| `--danger` / `--danger-bg` / `--danger-line` | `#AE2A22` / `#FCEAE8` / `#EFC4BF` | Status danger |
| `--info` / `--info-bg` / `--info-line` | `#1D4F91` / `#E8F0FB` / `#C4D8F2` | Status info |
| `--bubble-in` / `--bubble-in-line` | `#FFFFFF` / `#E3E7ED` | Assistant bubble |
| `--bubble-out` / `--bubble-out-line` | `#E6ECFD` / `#D2DBF8` | Owner bubble |
| `--bubble-ink` / `--bubble-meta` | `#141920` / `#5D6877` | Bubble text and time |
| `--chat-bg` | `#F2F4F7` | Chat canvas |
| `--overlay` | `rgba(15, 23, 42, 0.42)` | Sheet scrim |
| `--shadow-overlay` | `0 16px 40px rgba(15, 23, 42, 0.16)` | Drawer, toast |
| `--shadow-sheet` | `0 -12px 32px rgba(15, 23, 42, 0.16)` | Bottom sheet |
| `--banner-bg` / `--banner-ink` / `--banner-line` | `#FFF8E8` / `#6B4A00` / `#F0E3C4` | Demo banner |
| `--scrollbar-thumb` | `#CBD3DE` | Scrollbars |
| `--mark-bg` | `transparent` | Mark sits directly on light surfaces |
| `--avatar-bg` | `#EAEEFC` | Phone avatar tile |

Brand constants used by the inlined mark, not as UI accents: navy `#0F1A3A`, coral `#ED6864`. The coral appears only inside the mark.

### 2.3 Contrast

Measured with WCAG 2.x relative luminance. AA needs 4.5:1 for normal text and 3:1 for large text (18.66px bold or 24px regular). All body and meta pairs below pass AA.

| Theme | Pair | Ratio |
|---|---|---|
| Dark | `--ink` on `--bg` | 16.9:1 |
| Dark | `--ink` on `--surface-1` | 16.0:1 |
| Dark | `--ink-soft` on `--surface-1` | 11.3:1 |
| Dark | `--ink-muted` on `--surface-1` | 6.7:1 |
| Dark | `--ink-muted` on `--surface-2` | 6.35:1 |
| Dark | `--ink-muted` on `--surface-3` | 5.9:1 |
| Dark | `--accent` on `--surface-1` | 9.1:1 |
| Dark | `--accent-weak-ink` on `--accent-weak` | 10.5:1 |
| Dark | `--primary-ink` on `--primary-bg` | 17.6:1 |
| Dark | `--ok` on `--ok-bg` | 8.5:1 |
| Dark | `--warn` on `--warn-bg` | 9.8:1 |
| Dark | `--danger` on `--danger-bg` | 7.7:1 |
| Dark | `--info` on `--info-bg` | 8.4:1 |
| Dark | `--banner-ink` on `--banner-bg` | 9.4:1 |
| Light | `--ink` on `--surface-1` | 17.7:1 |
| Light | `--ink-soft` on `--surface-1` | 10.2:1 |
| Light | `--ink-muted` on `--surface-1` | 5.7:1 |
| Light | `--ink-muted` on `--bg` | 5.2:1 |
| Light | `--ink-muted` on `--surface-3` | 5.0:1 |
| Light | `--accent` on `--surface-1` | 6.5:1 |
| Light | `--on-accent` on `--accent` | 6.5:1 |
| Light | `--accent-weak-ink` on `--accent-weak` | 7.6:1 |
| Light | `--ok` on `--ok-bg` | 5.5:1 |
| Light | `--warn` on `--warn-bg` | 6.5:1 |
| Light | `--danger` on `--danger-bg` | 5.7:1 |
| Light | `--info` on `--info-bg` | 7.1:1 |
| Light | `--banner-ink` on `--banner-bg` | 7.6:1 |
| Light | `--bubble-meta` on `--bubble-out` | 4.8:1 (lowest text pair; still AA) |

Rules: disabled text is exempt from AA but should stay legible; status must always have a word, not colour alone; never put `--ink-muted` on `--surface-3` in dark below 11px; never place `--accent` text on `--accent-weak` in light.

### 2.4 Typography

System stacks only. No web fonts, no imports.

```css
--font-sans: ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
--font-mono: ui-monospace, "Cascadia Mono", "Segoe UI Mono", "SFMono-Regular", Menlo, Consolas, "Liberation Mono", monospace;
```

| Role | Token | Size / line | Weight | Tracking | Use |
|---|---|---|---|---|---|
| Metric | `--text-32` | 32 / 36 | 600 | -0.02em | TAT headline only |
| Page title | `--text-24` | 24 / 30 | 600 | -0.02em | Login h1 |
| Drawer title | `--text-20` | 20 / 26 | 600 | -0.015em | Drawer h2 |
| Panel title | `--text-16` | 16 / 22 | 600 | -0.01em | Panel h2, sheet title |
| Section title | `--text-14` | 14 / 20 | 600 | 0 | h3, detail section heads |
| Body (console) | `--text-13` | 13 / 20 | 400 | 0 | Console text, buttons, table cells |
| Body (phone) | `--text-15` | 15 / 22 | 400 | 0 | Chat, composer, phone copy |
| Small | `--text-12` | 12 / 18 | 400/500 | 0 | Notes, hints, table cells in compact |
| Meta | `--text-11` | 11 / 16 | 500 | 0.06em uppercase | Table heads, nav labels, modes labels, timestamps |
| Mono | `--font-mono` at 12/18 | 12 / 18 | 400/500 | 0 | JSON, IDs, actions, registration, code |

- Weights: 400, 500, 600 only. Never 700.
- Uppercase only for 11px meta and only for labels, never sentences.
- Table cells: 13/18, tabular numerals. Header: 11/16 uppercase 0.06em, `--ink-muted`.
- Numbers, money, percentages, durations, times, IDs: `font-variant-numeric: tabular-nums`. `body` sets it; `.num` is available explicitly.
- `--text-base` is 13px in dark and 15px in light. Do not hard-code 14px.
- Text can wrap; only single-line table cells and select options may ellipsis. Modes, banner and errors never truncate.

### 2.5 Space, size, shape

4px grid. Tokens: `--space-1` 4, `--space-2` 8, `--space-3` 12, `--space-4` 16, `--space-5` 20, `--space-6` 24, `--space-8` 32, `--space-10` 40, `--space-12` 48, `--space-16` 64.

| Item | Value |
|---|---|
| Console panel padding | 16px (12px inside compact panels) |
| Console panel gap | 16px |
| Console page padding | 24px (16px compact) |
| Sidebar padding | 12px |
| Table cell padding | 8px 12px (compact 6px 8px) |
| Table row height | 34-36px |
| Control heights | 32 default, 28 small, 40 phone primary, 44 touch minimum |
| Chat padding | 16px standalone, 16px inside device |
| Bubble padding | 8px 10px 6px; 15/22 |
| Stack gaps | 4 / 8 / 12 / 16; never 5, 7, 9, 10 outside a component |

Radii: `--radius-xs` 4 (badges, tags, avatar), `--radius-sm` 6 (buttons, inputs, chips, code), `--radius-md` 8 (cards, panels, drawer, sheet top). No radius above 8 except circles (stepper dots, status dots).

Borders: 1px hairline for surfaces and tables; 1px strong for controls; 2px outline for focus. No 2px decorative borders, no left borders wider than 2px except the notice variant (2px) and active nav inset (2px).

Elevation: cards and panels are flat. Only overlays:
- dark drawer/toast `0 18px 48px rgba(0,0,0,.55)`; light `0 16px 40px rgba(15,23,42,.16)`.
- sheet `0 -12px 32px` with the same theme colours.
- No shadow on buttons, inputs, cards, badges or hover states.

### 2.6 Motion tokens

| Token | Value | Use |
|---|---|---|
| `--dur-1` | 120ms | Hover, press, focus ring, row highlight |
| `--dur-2` | 160ms | Tab panel, toast in/out, message arrival, notice |
| `--dur-3` | 200ms | Drawer, sheet, funnel fill, stepper connector |
| `--ease-out` | `cubic-bezier(0.2, 0.7, 0.2, 1)` | All state transitions |
| `--ease-in-out` | `cubic-bezier(0.4, 0, 0.2, 1)` | Loops only |

Never animate `height`, `top`, `left` or `box-shadow` on scroll. Animate `opacity`, `transform`, `background-color`, `border-color`, `color` and `width` on bars only. No animation may delay an action: the state changes immediately and the transition is decoration on top.

`prefers-reduced-motion: reduce` collapses every duration to 0.01ms and every iteration to 1; state still changes, the typing dots become three static dots and skeletons become flat `--surface-3` blocks.

### 2.7 Focus

- Global: `:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 2px; }`
- Inputs and table rows: `outline-offset: 1px` (or inset for rows) so the ring sits on the control.
- Never `outline: none` without an equivalent visible ring. The phone composer puts the ring on the box with `:focus-within`.
- Dark focus ring is `#B7C6FF`; light focus ring is `#141920` (ink), so it stays visible on an accent-filled primary button.
- Focus is never hidden behind a sticky strip or drawer. On drawer open, focus moves into the drawer; on close it returns to the row that opened it.

---

## 3. Components

Class names below are implemented in `web/css/base.css`. Page CSS may add layout wrappers but must not restyle the states. Legacy names used by the current JavaScript (`.tab`, `.panel`, `.table`, `.msg`, `.bubble`, `.sheet-row`) are intentionally kept.

### 3.1 Buttons

```html
<button class="btn btn-primary">Send reminder</button>
<button class="btn btn-secondary btn-small">Open</button>
<button class="btn btn-ghost">Cancel</button>
<button class="btn btn-danger">Remove</button>
```

Base: inline-flex, centre, gap 8, min-height 32, padding 0 12, radius 6, border 1px transparent, font 13/16 weight 500, white-space nowrap, cursor pointer, `transition` 120ms. Small: 28px high, padding 0 8, font 12/16. Icon: 32x32 (28 small), padding 0. Block: width 100%.

| Variant | Default | Hover | Active | Disabled |
|---|---|---|---|---|
| Primary (dark) | bg `--primary-bg` `#F1F3F6`, ink `#0A0C0F` | bg `#FFFFFF` | bg `#E3E7ED` | opacity .45, not-allowed |
| Primary (light) | bg `--accent` `#2E4FD7`, ink white | bg `#2441B8` | bg `#1D369B` | opacity .45 |
| Secondary | bg `--surface-2`, border `--line-strong`, ink `--ink` | bg `--surface-3`, border `--line-hover` | bg `--surface-3` | opacity .45 |
| Ghost | transparent, ink `--ink-soft` | bg `--surface-3`, ink `--ink` | bg `--surface-3` | opacity .45 |
| Danger (quiet) | transparent, border `--danger-line`, ink `--danger` | bg `--danger-bg` | bg `--danger-bg`, border `--danger` | opacity .45 |

- Focus-visible: 2px `--focus-ring`, offset 2. Never remove.
- Loading: keep the label, add `.is-loading` and `aria-busy="true"`; a 12px ring spinner before the label, 800ms linear; width must not change. Disable during the request.
- Only one primary button per panel or dialog. Destructive confirmation in a dialog may use a solid danger fill; the console's "Reset demo" stays secondary, with the native confirm dialog.
- Links that act like buttons use `.linkish` (underlined, accent, 0 padding), not a ghost button.

### 3.2 Inputs, selects, textareas, fields

```html
<label class="field">
  <span class="field-label">Access code</span>
  <input class="input" type="password">
  <span class="field-hint">The code you were given.</span>
</label>
```

| State | Input | Select | Textarea |
|---|---|---|---|
| Default | 32px, padding 6 10, bg `--field-bg`, border 1px `--field-border`, radius 6, 13/18 | Native appearance, same box; `color-scheme` handles the arrow | min-height 72, padding 8 10, resize vertical |
| Hover | border `--field-border-hover` | same | same |
| Focus-visible | border `--accent`, outline 2px `--focus-ring` offset 1 | same | same |
| Disabled | bg `--surface-2`, ink `--ink-disabled`, not-allowed | same | same |
| Invalid | border `--danger`, `aria-invalid="true"`, error text below | same | same |

- Labels: 12/16, weight 500, `--ink-soft`. Placeholder `--ink-muted`, opacity 1. No floating labels.
- Hint 11/16 muted; error 11/16 danger with `role="alert"` or `aria-live="polite"` and `aria-describedby`.
- `.input--sm` is 28px high, 12/16. Use for select-in-toolbar and owner switcher.
- `.form-error` is the login/message error: 12/18 danger, `--danger-bg`, 1px `--danger-line`, radius 6, padding 8 10, `role="alert"`.
- Selects keep the native menu and arrow. `base.css` removes the native appearance of buttons and text inputs so the token backgrounds paint consistently; never re-enable a native button surface.
- Textareas: only the drawer reply box and baseline-style free text; max length shown as a tabular counter when within 200 characters of the cap.

### 3.3 Cards and panels

`.card` / `.panel`: bg `--surface-1`, border 1px `--line`, radius 8, padding 16, min-width 0, no shadow. `.panel` is a size container (`container-type: inline-size`).

- `.panel-head`: flex, wrap, align baseline, gap 4 8, margin-bottom 4.
- `.panel-title` / `.panel-head h2`: 16/22, 600, -0.01em.
- `.panel-note`: 12/18, `--ink-muted`, max 72ch, margin 0 0 12.
- `.panel-actions`: margin-left auto, flex gap 8, align centre.
- `.panel-foot`: border-top hairline, padding-top 12, margin-top 12.
- Interactive card: hover border `--line-strong`, 120ms; focus ring; no lift, no shadow.
- Never nest a card inside a card. A metric tile may sit inside a panel; it uses `--surface-2` and a hairline.

### 3.4 Tables

```html
<div class="table-wrap">
  <table class="table">
    <thead><tr><th scope="col">Owner</th><th scope="col" class="num">Issued</th></tr></thead>
    <tbody><tr data-clickable tabindex="0">...</tr></tbody>
  </table>
</div>
```

| Part | Spec |
|---|---|
| Wrapper | border 1px `--line`, radius 8, background `--surface-1`, `overflow-x:auto`, thin scrollbar |
| Header | bg `--surface-2`, 11/16, 500, uppercase, 0.06em, `--ink-muted`, height 32, border-bottom `--line` |
| Cell | padding 8 12, 13/18, border-bottom `--line`, vertical-align middle |
| Last row | no border |
| Row hover | background `--surface-2`, 120ms |
| Row selected/open | background `--accent-weak`; first cell `box-shadow: inset 2px 0 0 var(--accent)` |
| Row focus | `outline: 2px solid var(--focus-ring)`, offset -2; background `--surface-2` |
| Numeric | `.num` or `td.num`: right-aligned, tabular, no wrap; header also right |
| Long text | wrap, 2 lines max in a table; full text in the drawer or `title` |
| Empty | one row, `colspan` all, `.table-empty`: 24px padding, centred, muted |
| Compact | `.table--compact`: 6px 8px, 12/18 |
| Sticky header | `.table--sticky thead th { position: sticky; top: 0; z-index: 1; }` |

Tables may scroll horizontally inside `.table-wrap`; the page itself must never scroll horizontally. In the split compact console, the first column may be sticky with `position: sticky; left: 0; background: var(--surface-1)`.

### 3.5 Badges, status dots, chips

- `.badge`: inline-flex, min-height 20, padding 0 6, radius 4, 11/16, weight 500, sentence case, transparent border.
  - default: bg `--surface-3`, ink `--ink-soft`.
  - `.badge-ok` / `--warn` / `--danger` / `--info`: status text on the matching weak background.
  - `.badge-outline`: transparent, border `--line-strong`, ink `--ink-soft` (e.g. "Luxury").
  - `.badge-dot::before`: 5px circle in `currentColor`; use only with a word.
- `.sim-label`: plain 11/16 text in `--ink-muted`; no chip, no border. Used for "Sample data", "sample history", "entered by you, not measured", "Source: v2.0 adapter (mock file)".
- `.chip`: min-height 26, padding 0 8, radius 6, border 1px `--line-strong`, bg `--surface-1`, 12/16. Hover `--surface-3`; selected (`aria-pressed="true"`, `.is-active`) `--accent-weak` + `--accent-weak-ink` + border `--accent`; disabled .45. No pills.
- `.status` with `.status-dot`: 6px dot plus label; use for assistant/channel status in the modes area only if a word is also present.

State badges: Issued and Paid = ok; Payment pending = info; Reminded, Engaged, Quotes shown, Insurer chosen, Closed = neutral. Consent "No consent, not contacted" is neutral text, not danger; "Opted out" is warn. A refused send is danger text with the reason.

### 3.6 Tabs and sidebar navigation

- `.tabs`: flex, gap 2. `.tab`: 32 high, padding 0 10, radius 6, 13/16 500, `--ink-soft`, left-aligned; hover `--surface-3` + ink; selected/`.is-active` bg `--accent-weak`, ink `--accent-weak-ink`; focus ring.
- `.tabs--line`: for content tabs; 1px bottom border, 16px gap, 2px inset accent underline on the active tab, no fill.
- `.tabs--segmented`: bg `--surface-2`, 1px `--line`, padding 2, radius 8; tabs 28 high, radius 6.
- `.nav`: vertical, gap 2; `.nav-item` identical to tab but full width and 32 high. Active: `--accent-weak`, `--accent-weak-ink`, `box-shadow: inset 2px 0 0 var(--accent)`. `.nav-label` is 11/16 uppercase 0.06em muted; `.nav-section` margin-top 20.
- Keyboard: tabs follow the tab pattern (see Section 6); nav uses normal buttons/links and does not need roving tabindex.

### 3.7 The six-mark stepper ("This renewal")

```html
<ol class="stepper" aria-label="The six marks">
  <li class="stepper-step is-done"><span class="stepper-dot" aria-hidden="true">✓</span><span class="stepper-label">Reminder sent</span><span class="stepper-time">5:45:56 am</span></li>
  <li class="stepper-step is-current" aria-current="step">...</li>
  <li class="stepper-step">...</li>
</ol>
```

- Horizontal: 6 equal columns, no wrap at 560px and above. Dot 16px, 1.5px border, circle; connector 1px behind, from the previous dot centre to this dot centre. Labels 11/14, centred, max 2 lines; times 11 mono, tabular, `--ink-muted`.
- Done: dot filled `--accent`, border `--accent`, check glyph `--on-accent`; connector `--accent`; label `--ink`.
- Current: dot border 2px `--accent`, bg `--surface-1`, 3px `--accent-weak` ring; label `--ink`; time visible.
- Todo: dot border `--line-strong`, bg `--surface-1`; label muted; no timestamp is shown for an unreached mark (the accessible label still describes it).
- Final done state: all dots accent; the issued badge in the strip is the status (ok). Do not turn the whole stepper green.
- Compact (<720px container): hide `.stepper-time`; labels 11/14; dots 14. Below 520: 3 columns x 2 rows, with a 12px row gap and connectors only inside each row (the second row starts fresh). The split pane is never below 520, so the 6-column rule applies there.
- Vertical (`.stepper--vertical`, drawer timeline): one rail at left, dot 8px, label 13, time/relative 11 right or below. Vertical rail line `--line-strong`, completed rail `--accent`. No animation on old marks; a newly reached mark fades its dot in 160ms.

### 3.8 Funnel

- `.funnel`: rows separated by hairline. `.funnel-row`: grid `1fr auto`, areas label/count, rate, track; padding 10 0; 13/18.
- Label 13 500; count 13 600 tabular, right; rate 11/16 muted ("start", "69% of previous").
- Track 6px high, radius 2, bg `--surface-3`; fill `--accent`, radius 2, width from data, transition width 200ms ease-out.
- Bar lengths are relative to the largest stage. The last row has no bottom border.
- No 3D, no stacked bars, no gradients, no labels inside the fill (always above it).
- On first paint, animate from 0 to the value over 200ms; on later polls, animate only when the value changed. Reduced motion: instant.

### 3.9 Metric tiles

- `.metric`: label 11/16 uppercase 0.06em muted; value 32/36 600 -0.02em tabular; sub 12/18 muted.
- `.metric-grid`: `repeat(auto-fit, minmax(160px, 1fr))`, gap 12.
- `.metric-tile`: bg `--surface-2`, 1px `--line`, radius 8, padding 12 14. Inside a panel it is the only raised surface.
- Max 4 tiles in a row; at panel <520 stack to one column. The headline metric may sit beside a definition list at >=520; below it, stack.
- Units ("median", "90th percentile", "23 issued") are 12/18 muted, never part of the 32px number.
- The baseline tile ("Your process today") is a metric tile with a dashed? No. Use a solid 1px `--line-strong` border, the `sim-label` "entered by you, not measured", and an inline form. It is the only typed-in number on the console; never style it like a measured metric (no accent, no bar).

### 3.10 Drawer (renewal detail)

- `.drawer`: fixed overlay; `.drawer-panel` right side, width min(480px, 100%); top below the demo banner (or 0 when embedded with no banner), bottom 0; bg `--surface-1`; border-left 1px `--line`; shadow `--shadow-overlay`; display flex column.
- Header 56px, sticky; title 20/26 600; sub 12/18 muted; Close is a secondary small button (or ghost icon with `aria-label="Close"`).
- Body padding 16 20 32; sections separated by 1px `--line`; section titles 11/16 uppercase 0.06em muted; facts grid label 12/18 muted, value 13/20 ink.
- Timeline uses `.stepper--vertical`; conversation uses chat bubbles; tool calls use a mono `details` block; JSON uses `.code-block` (12/18 mono, `--surface-inset`, 1px line).
- Open: panel translates 16px from the right + fades in, 200ms ease-out; backdrop fades 160ms. Close: 160ms reverse, then `hidden`.
- Desktop console: no full-page scrim (the ops team keeps context); compact (<640px container) or phone drawer: full width and `--overlay` scrim.
- Focus: move to the title (tabindex -1) or the Close button; trap Tab; Esc closes; return focus to the opening row/button. Set `aria-modal="true"`, `role="dialog"`, `aria-labelledby`. Mark the background `inert` while open.
- The drawer must not cover the demo banner.

### 3.11 Notices and toasts

- `.notice`: flex, gap 8, padding 8 12, radius 6, border 1px `--line`, bg `--surface-2`, 12/18, ink. Variants add a 2px left rule and weak bg: ok, warn, danger, info. Text stays `--ink`/`--ink-soft`; do not make the whole area red.
- `.notice-title` 12/18 600; `.notice-text` 12/18 `--ink-soft`.
- `.toast`: fixed bottom-right 16, max-width 360, bg `--surface-1`, 1px `--line`, radius 8, shadow overlay, padding 10 12, 12/18; enters with 4px translate + fade, 160ms; leaves 160ms. One at a time. Auto-dismiss after 5s; errors persist until resolved. `role="status"`, `aria-live="polite"`.
- Inline console notice (`.con-notice`) may keep its page class but must use the notice colours and a 32px height; errors stay until a poll succeeds. Never truncate.
- Reduced motion: opacity only.

### 3.12 Skeletons and empty states

- `.skeleton`: bg `--surface-3`, radius 4, pulse opacity .55 to 1, 1400ms ease-in-out; no gradient, no shimmer. Variants: `.skeleton--text` (12px high), `.skeleton--title` (16px high, 40% width), `.skeleton--metric` (32px high, 120px wide). Match the final dimensions to avoid layout shift. Show only on first paint after 150ms; never on a 2-second poll.
- `.empty`: flex column, centre, padding 32 24, text-align centre. Title 14/20 600; text 12/18 muted, max 44ch; action 12px secondary button. No illustration, no icon, no emoji. Use for: no renewal matches these filters; no conversation needs a person right now; no choices yet; no policy yet; no messages yet.
- Loading in the drawer: three skeleton lines, not "Loading..." alone for more than 400ms.

### 3.13 Chat: thread, bubbles, controls

- `.chat`: scroll container, bg `--chat-bg`, padding 16, `overscroll-behavior: contain`, thin scrollbar. Display flex column so few messages sit at the top, not vertically centred.
- `.chat-day`: centred, 11/16 uppercase 0.08em `--ink-muted`, margin 12 0 16. No pill background.
- `.msg`: flex column, align start, gap 4, margin-bottom 10. `.msg-out-owner` / `.msg-out`: align end.
- `.bubble`: max-width `min(84%, 420px)`, padding 8 10 6, radius `8px 8px 8px 4px`, bg `--bubble-in`, border 1px `--bubble-in-line`, color `--bubble-ink`, 15/22, `overflow-wrap:anywhere`. Owner: bg `--bubble-out`, border `--bubble-out-line`, radius `8px 8px 4px 8px`, max-width `min(80%, 360px)`. Do not use a full 16px bubble radius; do not use 520px-wide bubbles.
- `.bubble-text`: `white-space: pre-wrap`. Preserve the numbered price lines and line breaks from the server.
- `.bubble-label`: 11/14 600, accent; shown above the text only for "Simulated assistant" or "Team member". Simulated uses `--warn`. No chip background.
- `.bubble-meta`: flex, justify end, gap 6, margin-top 2, 11/14, tabular, `--bubble-meta`. Assistant meta justifies start. Shows the template/session tag and "5:45 pm". The tag is 11/14, lower case ("template", "session"), muted, `title` explains it; no badge.
- `.msg-pending .bubble`: opacity .72; meta "Sending...". `.msg-failed .bubble`: border `--danger-line`, meta danger, text "Not sent" (do not fill the bubble red).
- `.typing`: assistant row with a white/inset bubble of three 5px dots, 1.2s loop, `aria-label="The assistant is typing"`; reduced motion static dots.
- `.controls`: under an assistant bubble, flex column, align start, gap 6, max-width 340, margin-top 6.
- `.ctl`: 30px high (40px on phone), padding 0 10, radius 6, border 1px `--line-strong`, bg `--surface-1`, 13/16 500, text left; hover `--surface-3`; disabled .45; focus ring. Icon `.ctl-mark` 14px muted. Max 3 reply buttons per message; the list button is one row.
- `.quick-replies`: flex wrap, gap 6, margin-top 6. `.quick-reply`: chip-like, 28px high, 12/16, radius 6; selected/pressed accent weak. Use for tap-only options that are not part of the message body.
- `.doc`: file row, flex, gap 10, padding 8 10, border `--line`, radius 6, bg `--surface-2`; `.doc-icon` 32x32, radius 4, 11px mono; `.doc-name` 13/16 500; `.doc-sub` 11/16 muted. Hover `--surface-3`.
- Message arrival: opacity 0 to 1 and 4px rise, 160ms ease-out. Only new nodes animate. Do not animate the whole thread on poll.

### 3.14 Composer

- `.composer`: top hairline, bg `--surface-1`, padding 8 16 12; inside the device, bottom padding includes safe area.
- `.composer-box`: flex, align flex-end, gap 8, min-height 44, padding 6 6 6 12, bg `--field-bg`, border 1px `--field-border`, radius 8; hover border `--field-border-hover`; `:focus-within` border `--accent` + 1px `--accent` ring.
- Input 15/22, no own border or outline; placeholder "Type a message"; `maxlength="2000"`, `enterkeyhint="send"`, Enter sends, Shift+Enter is not needed (single-line).
- `.composer-count`: 11/14 tabular muted, shown from 1800 chars, turns `--warn` at 1900, `--danger` at 2000. Do not hide it behind the send button.
- Send: 36x36 visual, radius 6, bg `--accent`, icon `--on-accent`; hover `--accent-hover`; disabled opacity .4; `aria-label="Send"`. Keep a 44px hit area with padding if possible. 16px arrow SVG, 1.6 stroke, no emoji.
- Touch targets on phone: composer send 40-44 effective, quick replies 36-40, sheet rows 48, owner select 32-36 inside a 44 bar.

### 3.15 Bottom sheet (JSON-defined options)

- `.sheet`: fixed inset, z-index 70, flex column, justify end. `.sheet-backdrop`: absolute inset, `--overlay`, fade 160ms. Click closes.
- `.sheet-panel`: relative, max-height min(72vh, 560px), overflow auto, bg `--surface-1`, radius 8 8 0 0, border-top 1px `--line`, shadow sheet, padding 8 16 calc(16 + safe area); slides up 12px + fade, 200ms ease-out.
- `.sheet-grip`: 32x3, radius 2, `--line-strong`, centred, margin 0 auto 8.
- `.sheet-head`: flex, space-between, title 16/22 600; Close is ghost small, 28 high.
- `.sheet-rows`: list; `.sheet-row`: full width, min-height 48, padding 10 4, text left, border-bottom hairline, radius 0; hover `--surface-3`; focus ring inset. Title 14/20 500; description 12/18 muted.
- Open: focus the first row; trap Tab; Esc and backdrop close; restore focus to the list button. `role="dialog"`, `aria-modal="true"`, `aria-labelledby`.

### 3.16 Owner switcher

- `.owner-switcher`: 44px row, bg `--surface-1`, bottom hairline, padding 0 16, flex align centre gap 8.
- `.owner-label`: 11/16 uppercase 0.06em muted, "Viewing as".
- Select: `.input .input--sm` flex 1, min-width 0, height 32, transparent bg, border transparent; hover `--field-border` + field bg; focus ring. Selected text ellipsis; the native menu shows the full option. Groups "Demo owners" and "Sample history".
- Disabled while loading: "Loading owners..." with .45 opacity. Never replace the select with a list of buttons.

### 3.17 Demo banner

- `.demo-banner`: sticky top 0, z-index 80, full width, min-height 28, padding 4 16, centred, 12/16 weight 500, letter-spacing 0.01em, bg/ink/line from the theme. Low-key: no icon, no glow, no all caps.
- Exact copy: "Demo. Sample data. No real messages, payments or policies." One banner per page. In the split, the outer banner is the only one; `html.embedded .demo-banner` is hidden inside both iframes.
- The banner must remain visible at every viewport and must not scroll away in the split.

### 3.18 Brand lockup

```html
<div class="brand-lockup">
  <svg class="hd-mark">...</svg>
  <div class="brand-text">
    <div class="brand-name">Renewals</div>
    <div class="brand-partner">Demo Motors Insurance Broking</div>
  </div>
</div>
```

- Flex, gap 10, align centre, min-width 0. `.brand-name` 13/18 600 -0.01em. `.brand-partner` 11/14 `--ink-muted`, max 2 lines, never truncate in the sidebar; compact top bar one line ellipsis.
- Dark theme: the mark sits on a 28x28 `--mark-bg` tile, radius 6, 4px padding, so the navy block is visible on near-black. Light theme: transparent tile, mark 22px.
- The partner name comes from the API (`header.partner`). Never hard-code a partner in HTML. The product name is always "Renewals". The phone header uses "Ria" / "Automated renewal assistant"; the owner is identified in the owner switcher.
- No other logos, no insurer logos. Insurers are text badges.

### 3.19 Login card

- `.centered`: min-height calc(100dvh - banner), grid place-items centre, padding 24.
- `.login-card`: width min(400px, 100%), padding 24, bg `--surface-1`, border 1px `--line`, radius 8, no shadow.
- Brand lockup, 20px gap, h1 24/30 600 -0.02em, note 13/20 `--ink-soft`, form field 12px gap, primary button full width 36 high, error above the form.
- No background art, no gradient, no partner logo, no "Welcome back".
- Footer inside the card: 11/16 muted, border-top hairline, margin-top 16, padding-top 12: "Access is by invitation. The demo runs on sample data." (optional; keep the existing copy otherwise).
- Focus starts on the access-code input (`autofocus`); Enter submits; error announced with `role="alert"`.

### 3.20 Payment card (inline CSS in `app/payments/page.py`)

The payment page does not load `base.css`; it must repeat these values in its inline CSS. It is a light surface even though the console is dark.

- Canvas `#F3F5F7`; card `#FFFFFF`, max-width 420, border 1px `#E3E7ED`, radius 8, padding 24; no shadow.
- Add the exact demo banner as a 28px strip above the card: bg `#FFF8E8`, ink `#6B4A00`, 12px centred. Keep the existing "DEMO. Simulated payment. No money moves." badge (bg `#FFF3D1`, ink `#7A4E00`, 11px, radius 4).
- h1 20/26 600 `#141920`; sub 12/18 `#5D6877`; rows 13/20 with labels `#5D6877` and values `#141920`; amount 32/36 600 tabular.
- Primary button: bg `#2E4FD7`, white, 40 high, radius 6, 14/20 500; hover `#2441B8`; disabled .45. Secondary: white, border `#CBD3DE`, ink `#141920`; hover `#F8F9FB`.
- Success `#1B6E45` on `#E6F5EC`; failure `#AE2A22` on `#FCEAE8`; focus 2px `#141920`, offset 2.
- Never ask for card details; keep the existing "Do not enter any card details anywhere in this demo." line.

---

## 4. Page blueprints

Measurements are in CSS pixels at the stated viewport/container width. Breakpoints are container-based where the page can be embedded.

### 4.1 Console, standalone 1440 x 900

```
0    +---------------------------------------------------------------- 1440 --+
28   | Demo. Sample data. No real messages, payments or policies.            | 28
     +---------- 240 ----------+---------------------------------------------+
     | [mark] Renewals         | This renewal   Rohan Mehta ... [Open]  0m20s| 96 strip
     | Demo Motors Insurance   |  o---o---o---o---o---o                      |
     | Broking                 |  Reminder First Quotes Chosen Payment Policy|
     |                         +---------------------------------------------+
     | RENEWALS  (active)      | 24                                          |
     | Integration             | +-- Funnel 568 ------+ +-- TAT 568 -------+ |
     | Audit                   | | title / note       | | 41 min 0 s median| |
     |                         | | 6 rows, bars 6px   | | baseline tile    | |
     | Dealer                  | |                    | | 4 stage bars     | |
     | [All dealers       v]   | +--------------------+ +------------------+ |
     |                         | +-- Needs a person (full 1152) -----------+ |
     |                         | +-- Renewal book (full 1152) ------------+ |
     | (auto)                  | +-- Dealers 568 -----+ +-- Insurer mix ---+ |
     | WHAT IS REAL            | |                    | |                  | |
     | ASSISTANT               | +--------------------+ +------------------+ |
     | Simulated (RENEWALS...) | 48 bottom padding                           |
     | CHANNEL                 |                                             |
     | Simulated               |                                             |
     | ... six modes ...       |                                             |
     | [Reset demo]            |                                             |
     +-------------------------+---------------------------------------------+
```

- Banner 28, full width, sticky. Shell height `100dvh - 28`.
- Sidebar 240, padding 12, border-right 1px. Brand block 52 high. Nav starts 20 below. Dealer filter 20 below nav. Modes footer `margin-top:auto`, 6 stacked label/value rows (label 11 uppercase, value 11/14 below it, full width, wrap, no truncation), then Reset 32 high. Stacked rows are deliberate: a 72px label column split words such as "Simulated" in half.
- Main: padding 24, content max-width 1280 (1152 here).
- Strip: 96 high, sticky under the banner, bg `--surface-1`, bottom hairline; head row 20, gap 8, stepper 40; Open 28; clock 12/16 tabular, right.
- Grid: 2 columns, gap 16, min 360. Panel padding 16. Panel title 16/22, note 12/18, table 13/18. TAT metric 32/36.
- Needs a person and Renewal book span both columns. Dealers/Insurer mix two columns.
- Drawer: 480 wide, top below the banner (28), full height; overlay content but not banner.

### 4.2 Console tabs: needs a person, book, integration, audit

All tabs share the same 1152px content column, 16px gaps and 16px panel padding at 1440. Only the internals change.

**Needs a person** (full width, min table 760px, horizontal scroll inside the wrapper):

```
+-- Needs a person (1152) --------------------------------------------+
| Owner 180      Reason 1fr                    Waiting 96  With 160  |
| Rohan Mehta    policy change: different IDV   3 h 0 min  Waiting... |
| + DLR-L03      When the owner is priced...                 [Open]   |
|                Why a person is needed: ...                           |
+---------------------------------------------------------------------+
```

Row 56-72px, reason two lines maximum, waiting tabular 12, With 12, actions right aligned. "Take over" is the only primary small button in the row. Empty state inside the panel, not a blank table.

**Renewal book** (full width, min table 900px, horizontal scroll; first column sticky at compact):

```
| Owner and mobile 200 | Vehicle 180 | Dealer 170 | Expiry 120 | State 110 | Consent 80 | Contact 140 | Action 130 |
| Rohan Mehta          | Tata Nexon  | Demo ...   | 18 Nov 2026| Reminded  | Yes        | Can be ...  | [Send]     |
| +91 ••••••••101      | DL3CAB1234  |            | in 12 days |           |            |             | Sent (1)   |
```

Header 32, row 42-52, name 600 13, secondary line 11 mono muted. Refusal notes under the action in danger 11/14, success in ok. The row is a tab stop; the button inside does not trigger the row open. Dealer filter is global, state filter sits in the panel head (right, 28 high).

**Integration** (full width):

```
+-- Integration with v2.0 (1152) ------------------------------------+
| badge IN  fetch_renewals_due(...) -> {items, next_cursor}           | 56
| badge OUT push_status(...) -> Ack                                   |
| badge OUT push_renewed_policy(...) -> Ack                           |
+---------------------------------------------------------------------+
+-- IN: renewals due 568 --+  +-- OUT: status and policy 568 --------+
| details RenewalDue ...   |  | details status ... [accepted]        |
| JSON 12/18, max height   |  | JSON 12/18                           |
+--------------------------+  +--------------------------------------+
+-- In the pilot (1152) --------------------------------------------+
| [Proposed, not in this demo] table 4 cols; two proposed calls       |
+---------------------------------------------------------------------+
```

Call rows 56px, signature mono 13, description 12 muted. JSON boxes have a 1px border, 6 radius, 13 summary, 12/18 mono body, open by default for newest. Pilot table 12/18 with status badge warn. The mock label "Mock v2.0 adapter. No real system called." sits in the panel head, never truncated.

**Audit** (full width):

```
| Time 180 | Renewal 180 | Actor 140 | Action 200 | Detail 1fr |
| 30 Nov 2026, 5:45:56 am | Rohan Mehta | v2_adapter | v2_status_pushed | {"..."} |
```

Time 12 tabular nowrap; renewal is a link/button (accent underline) that opens the drawer; actor and action mono 12; detail mono 12, wrap anywhere, max 520px, no ellipsis. Row 40. Header sticky inside a 640px scroll area if needed. Empty state "No audit rows yet."

### 4.3 Console compact, 560-700 container (split pane)

```
+------------------------------- 560 --------------------------------+
| [mark] Renewals   Renewals | Integration | Audit        [Reset]   | 56 top bar
| Demo Motors Insurance Broking (one line, ellipsis when <620)         |
+--------------------------------------------------------------------+
| Dealer  [All dealers v]                              Sample data    | 44 scope
+--------------------------------------------------------------------+
| THIS RENEWAL   Rohan Mehta · Tata Nexon      [Open]                 | 108 strip
| 0 min 20 s since the reminder...                                   |
| o----o----o----o----o----o                                         |
| Rem  First Quotes Chosen Pay   Policy                              |
+--------------------------------------------------------------------+
| 16                                                                 |
| +-- Funnel 528 --------------------------------------------------+ |
| +-- TAT 528 -----------------------------------------------------+ |
| +-- Needs a person 528 ------------------------------------------+ |
| +-- Renewal book 528 (horizontal scroll, sticky first column) ---+ |
| +-- Dealers 528 -------------------------------------------------+ |
| +-- Insurer mix 528 ---------------------------------------------+ |
| 16                                                                 |
| WHAT IS REAL (3 x 2 grid, 11px)                                    |
| [Reset demo]                                                       |
+--------------------------------------------------------------------+
```

- Container breakpoints: put `container-type: inline-size; container-name: console` on the console shell (not on the viewport), then use `@container console (max-width: ...)`. Sidebar layout >=900; compact top bar <900. Two-column panels >=720; single <720. Stepper timestamps hidden <720. TAT two-column >=520; stack <520. The split pane is the container, so the same CSS gives compact mode at 560-700 without a second stylesheet.
- Top bar 56: brand left (mark 24, name 13, partner 11 one line), tabs segmented 28 high, Reset secondary small right. No wrapping into a "blob"; if under 600, hide the partner line before hiding a tab.
- Scope row 44: Dealer label 11 uppercase, select 28, right "Sample data" `.sim-label`. The dealer filter is global; the state filter stays in the book panel head.
- Strip 108: head row (title 11 uppercase, who 13, state badge, Open), clock on its own 11/16 line (left) below 640 container, then 6 marks. Dots 14, labels 11/14, times hidden. Six columns, never 3+3 with crossing connectors.
- Content padding 16; panel padding 12; table compact 12/18; drawer full width with scrim at <640.
- Modes footer: 3 columns x 2 rows, mode label above value, 11px, full width, no truncation; then Reset. It sits at the end of the content, never in the top bar.

### 4.4 Phone, standalone 390 x 844

```
+------------------------------- 390 -------------------------------+
| Demo. Sample data. No real messages, payments or policies.        | 28
+-------------------------------------------------------------------+
| [mark] Ria                         [Simulated channel]            | 56
| Automated renewal assistant                                      |
+-------------------------------------------------------------------+
| Viewing as  [Rohan Mehta · Tata Nexon · DL3C... v]                | 44
+-------------------------------------------------------------------+
| 16                                                                 |
|                 30 NOV 2026                                        | 24
| +-- assistant 84% (<=300) ---------------------+                   |
| | Hi Rohan, this is Ria...                     |                   |
| | template                              5:45 am|                   |
| +----------------------------------------------+                   |
| [See renewal options] [Remind me later] ...                        |
|                                        +-- owner 80% --+           |
|                                        | See options   |           |
|                                        |         5:46am|           |
|                                        +---------------+           |
|                                                                    |
+-------------------------------------------------------------------+
| [ Type a message                              ] [ -> ]            | 64
+-------------------------------------------------------------------+
```

- Header 56: mark avatar 32 on `--avatar-bg`, title "Ria" 15/20 600, sub "Automated renewal assistant" 12/16 muted, right badge "Simulated channel" 11. At <360, move the badge under the title or hide only the badge text visually (keep it in the accessible name; the string must stay in the page).
- Owner bar 44: label "Viewing as" + select (32 high). This identifies the phone being simulated; the header identifies who the owner is chatting with.
- Chat padding 16, date 11 uppercase, message gap 10, assistant bubble max 84% / 300 at 390, owner 80% / 280. Bubble 15/22, padding 8 10 6. Meta 11.
- Composer 64 including padding; 44 box; send 36. Total chrome 28 + 56 + 44 + 64 = 192, leaving 652 for chat at 844.
- No horizontal page scroll. Long price lines wrap inside the bubble.
- Standalone >=900: centre a 720px app surface on `--bg`; header, owner bar, chat and composer all inside it; no second sidebar.

### 4.5 Phone inside the split (pane ~700-900 wide)

```
+----------------------------- phone pane ----------------------------+
| 16                                                                  |
|   +----------------------- device 430 ---------------------------+  |
|   | header 56  [mark] Ria             [Simulated channel]        |  |
|   | owner bar 44 [Viewing as ...]                                |  |
|   | chat (flex)                                                  |  |
|   | composer 64                                                  |  |
|   +--------------------------------------------------------------+  |
| 16                                                                  |
+---------------------------------------------------------------------+
```

- Page background `--stage-phone-bg` (`#E9EBEF`); device surface `--surface-1` (`#FFFFFF`), border 1px `--stage-phone-line`, radius 8, shadow overlay, max-width 430, height calc(100% - 32px), centred. At pane <640, drop the device frame and padding: full-bleed light phone. At <480, still full bleed.
- The device height is the iframe height; header and composer stay fixed inside, chat scrolls. Do not let the device exceed the pane or produce an outer scrollbar.
- Overlays follow the device, not the iframe. `.sheet` and any toast are `position: fixed` by default; in `html.embedded`, phone CSS sets them `position: absolute; inset: 0` inside the 430px device card, so the sheet never becomes 892px wide. The console drawer stays fixed to the console pane, which is correct for that surface.
- The phone page's own banner is hidden by `html.embedded`; the split banner is the only one.

### 4.6 Split shell, 1600 x 1000

```
+------------------------------------------------------------------ 1600 --+
| Demo. Sample data. No real messages, payments or policies.               | 28
+---------------------------------------------------------------------------+
| 12  +-- Owner's phone --------------------+  +-- Operations console --+  |
|     | label 28                           |  | label 28               |  |
|     | +--------------------------------+ |  | +--------------------+ |  |
|     | | iframe /phone  (light)         | |  | | iframe /console     | |  |
|     | | device 430 centred             | |  | | dark, compact       | |  |
|     | |                                | |  | |                    | |  |
|     | +--------------------------------+ |  | +--------------------+ |  |
|     | 1fr (892)                        |  | clamp 560-700 (672)    |  |
|     +----------------------------------+  +------------------------+  |
| 12                                                                        |
+---------------------------------------------------------------------------+
```

- Banner 28, sticky, single. Stage padding 12, gap 12, bg `--stage-bg` (`#07090C`). Pane height `100dvh - 28 - 24`.
- Grid: `minmax(0, 1fr) clamp(560px, 42vw, 700px)`. Phone left, console right, as the demo script says. Never let the console fall below 560; never let the phone pane become a full-width stretched thread.
- Each pane: border 1px `--line`, radius 8, overflow hidden, flex column. Label row 28 (11/16 uppercase 0.06em muted, bg `--surface-2`, bottom hairline); optional note right ("Simulated channel", "Sample data"). Iframe fills the rest, no border, block.
- The phone pane's iframe is a light surface inside the dark stage; the console pane is dark. This is the deliberate contrast.
- Stack below 1080 viewport: one column, phone first, console second; page scrolls. Pane heights `min(70vh, 680px)` and `min(86vh, 860px)`; labels stay. Under 720, heights `72vh` and `88vh`.
- No inter-frame JavaScript. The outer page only marks ready after both iframes load.

### 4.7 Login, 1600 x 1000

```
+------------------------------------------------------------------ 1600 --+
| Demo. Sample data. No real messages, payments or policies.               | 28
|                                                                          |
|                         +---- 400 ----+                                  |
|                         | [mark] Renewals                         |     |
|                         |                                         |     |
|                         | Ria Renewals demo                       |     |
|                         | This demo is shared by link. Enter the  |     |
|                         | access code you were given.             |     |
|                         | Access code                             |     |
|                         | [ ................ ]                    |     |
|                         | [ Open the demo ]                       |     |
|                         | Access by invitation. Sample data.      |     |
|                         +-----------------------------------------+     |
+--------------------------------------------------------------------------+
```

- Card 400 wide, padding 24, radius 8, border 1px. Centred horizontally and vertically in the space below the banner. No background decoration. Focus the input on load.

### 4.8 Payment, 420 card

Light canvas, exact banner strip 28, card 420 with badge, title, partner subline, three rows (insurer, vehicle, registration), amount 32, two buttons full width 40 (primary "Pay ...", secondary "Simulate a failed payment"), legal line 12/18 muted. Success/failed pages keep the same card and banner. See 3.20 for values.

---

## 5. Interaction and motion

### 5.1 Tabs

- Pattern: `role="tablist"`, `role="tab"` with `aria-selected`, `aria-controls`, `role="tabpanel"` with `aria-labelledby` and `tabindex="0"`. Roving tabindex: only the active tab is 0.
- Click switches immediately. ArrowLeft/ArrowRight move selection and focus; Home/End jump. Activating a tab closes the renewal drawer so the new panel is not read under it.
- Panel enter: opacity 0 to 1 + 4px rise, 160ms ease-out. Leaving panel is hidden immediately. No slide across the screen.
- Switching preserves filters, scroll position of the main column and the open row state (unless the drawer closed it deliberately).

### 5.2 Drawer

- Open on row click, Enter or Space; also from the strip Open and handoff Open. Focus moves to the drawer title (tabindex -1) or Close. The body gets `aria-modal`, `role="dialog"`; background shell gets `inert`.
- Panel: translateX(16px) + opacity, 200ms ease-out. Backdrop (compact/phone) 160ms. Close: 160ms then `hidden`.
- Esc closes. Tab/Shift+Tab cycle inside. Focus returns to the triggering row/button; if it disappeared after a poll, focus the book panel heading.
- The drawer polls with the page but must not steal focus, scroll or re-render the reply box while the operator types. Preserve the half-typed reply and scroll position.
- Closing the drawer is a real state change: the row loses `.is-open` and its `aria-expanded="false"`.

### 5.3 Stepper, funnel, metrics

- A newly reached stepper mark: dot fill/opacity 160ms, connector scaleX 200ms left-to-right, label colour 160ms. Current ring fades in 120ms. No looping pulse.
- The strip clock ticks once a second; only the digits change. Do not animate the number, do not announce every tick (`aria-live="off"`). On issue, replace the ticking line with the two final times in one 160ms fade and announce once through the polite notice: "Policy issued. Reminder to policy: 4 min 12 s. First reply to policy: 3 min 40 s."
- Funnel bars animate width 200ms on first data and when the value changes, with a 20ms stagger down the rows. No animation when the value is unchanged; reduced motion instant.
- Metric count-up is optional and only on first paint, 200ms, tabular; never on a 2-second poll. It must not animate from a wrong value; the final value is set at the end.
- Table row hover/selected 120ms. No row lift or shadow.

### 5.4 Notices, toasts, errors

- Inline notice enters 160ms opacity/4px, auto-dismiss after 5s for ok/info; danger stays until the next successful poll or explicit dismissal.
- Toast 160ms in, 5s, 160ms out. One at a time; a newer message replaces the old one. Errors do not auto-dismiss.
- Baseline save: disable Save, label "Saving..." (no width jump), on success update value and show "Saved." notice; on error show the API message under the field and keep the typed value. Reset demo: disable and label "Resetting...", show an info notice, then "The demo is reset."; restore the label in `finally`.
- Send reminder: button disabled + "Sending..." for the request; then the row note "Sent (reminder N)" or "Refused: reason" appears under the row, with a short notice for refusals. The clock starts from the server's data, not the button press.

### 5.5 Phone: messages, typing, sheet, owner switching

- Owner message: appears immediately at 100% opacity in a pending state (meta "Sending..."); it settles into the stored message without a second animation. Failure keeps the bubble with "Not sent" in danger; the composer is enabled again.
- Assistant reply: fade + 4px rise, 160ms, appended at the bottom. If the owner is within 80px of the bottom, scroll to bottom; otherwise show a subtle "New message" affordance? No. Keep the scroll position and let the new message sit below; the next poll must not yank.
- Typing indicator: 3 dots, 1.2s loop, shown while a send is pending, removed when the reply arrives. `aria-label` on the row; reduced motion static.
- Sheet: open 200ms up, backdrop 160ms; focus first row; Esc, backdrop and Close all close; focus returns to the list button. Sending from a row closes the sheet first, then shows the pending state.
- Owner switch: selection change clears the thread (or crossfades 120ms), scrolls to the first message or bottom, keeps the select focused, updates `#c=id` in the URL. Late responses from the previous conversation are dropped (the JS generation counter already does this).
- Chat empty: "No messages yet. The first reminder is sent from the operations console." centred, 14/20 muted, no illustration.
- Composer: Enter sends, empty/whitespace does nothing, 2000 cap, count appears at 1800, send disabled while sending or with no conversation.

### 5.6 Split shell

- Banner once; both iframes load independently; the outer page calls `markReady()` after `load` (already in `index.html`).
- Pane labels are static. No drag handles, no resizers, no animation on load beyond the iframes' own first paint. At <1080 the page stacks and scrolls; the banner stays sticky.
- Each iframe has a descriptive `title`; the phone title mentions the simulated channel, the console title says operations console.

### 5.7 Polling and refresh behaviour (real interactivity)

- Console polls summary + book every 2000ms; phone polls messages every 1000ms. Keep those intervals.
- First paint: skeletons only after 150ms; then real content. Never show a spinner on later polls. If a poll fails: show one persistent danger notice ("Cannot reach the demo server. Trying again...") and keep the last good data; clear it on the next success. Do not clear a user's action notice with a poll success unless the notice was a poll error.
- Redraw only changed sections (the current JS already tracks JSON snapshots). Preserve focus, selection, scroll, open `<details>`, the half-typed baseline/reply text, and the open drawer.
- A reset clears filters, drawer, row notes, open JSON and skeletons; then reloads. No stale names.
- All interactive controls must work with the keyboard alone. There are no hover-only actions.

---

## 6. Accessibility

### 6.1 Focus order

- **Console**: skip link -> sidebar nav tabs -> dealer select -> Reset demo -> strip Open -> main panels in DOM order -> drawer (when open) -> back to trigger. Drawer is modal and traps focus.
- **Phone**: skip link -> owner switcher -> message quick replies/list buttons -> composer input -> send. The chat itself is a live region, not a tab stop.
- **Split**: banner (not focusable) -> phone iframe -> console iframe. Each iframe has a title; the labels are not focusable.
- **Login**: access-code input -> submit. **Payment**: primary -> secondary -> retry.

### 6.2 Keyboard support

| Control | Keys |
|---|---|
| Tabs | Left/Right arrows, Home/End; Enter/Space activates; roving tabindex |
| Sidebar nav | Normal Tab/Enter/Space (buttons) |
| Table row | Tab to row, Enter or Space opens the drawer; `aria-haspopup="dialog"` |
| Drawer | Esc closes; Tab/Shift+Tab cycle; focus returns to trigger |
| Sheet | Esc closes; Tab/Shift+Tab cycle; first row focused; focus returns to list button |
| Summary/details | Enter/Space toggles (native) |
| Composer | Enter sends; Tab to send |
| Message quick reply | Enter/Space |
| Select | Native keyboard behaviour; never replace |
| Reset demo | Native confirm dialog; Enter confirms, Esc cancels |

No keyboard trap except modal drawer/sheet. No global key handler that steals typing. Do not use `accesskey`.

### 6.3 ARIA patterns

- Tabs: `role="tablist"`, `role="tab"`, `aria-selected`, `aria-controls`, `role="tabpanel"`, `aria-labelledby`, `tabindex="0"` on the active panel only.
- Drawer: `role="dialog"`, `aria-modal="true"`, `aria-labelledby` the title, `aria-describedby` the subline if useful; background `inert`; `hidden` when closed.
- Sheet: same dialog pattern with `aria-labelledby="sheet-title"`; backdrop `aria-hidden="true"`; the list button has `aria-haspopup="dialog"`.
- Table rows: `tabindex="0"`, `aria-haspopup="dialog"`, `aria-expanded` when the drawer is open on that row; native table semantics, `th scope="col"`.
- Notices: `role="status"` for polite info/success; `role="alert"` for errors. One live region per page, text set with `textContent`.
- Chat: `aria-live="polite"` on the message list, `aria-relevant="additions"`; do not re-render existing nodes. Author and template tags are text, not colour-only. Typing row has `aria-label="The assistant is typing"`.
- Status: colour plus word; badges read as text. The stepper has an accessible label and `aria-current="step"`; completed marks announce label + time through their text content.
- The mode list has `aria-label="What is real and what is simulated"`; each row is a label/value pair. Never truncate its text.
- Images: there are none. The mark is `aria-hidden="true"` when decorative, or has a title when it is the only brand identifier.
- Forms: label bound with `for`/`id`; `aria-invalid` and `aria-describedby` on errors; error text is not a placeholder.

### 6.4 Contrast, zoom, targets

- AA on both themes for all text at its rendered size (Section 2.3). Focus rings are visible against the page and the component fill. Disabled text is exempt but never below ~3:1.
- 200% zoom: no clipped text, no horizontal page scroll; tables scroll inside their wrapper; the console compact top bar switches before it collides; the phone remains usable at 320px.
- Target sizes: 32px minimum on console, 44px preferred on phone (send 36 visual with a 44 hit area, sheet rows 48, quick replies 36-40).
- No information conveyed by colour alone: status words, numeric labels, prefixes ("Refused:", "Not sent"), icons with text.

### 6.5 Reduced motion

- Global media query sets durations to 0.01ms and iterations to 1. Typing dots static; skeletons flat; no drawer/sheet slide (instant); no funnel width animation; chat messages appear without motion; clock digits change without fade.
- Do not use `scroll-behavior: smooth` anywhere. Chat auto-scroll is instant.

---

## 7. Copy rules

- Sentence case everywhere: "Send reminder", "Needs a person", "No renewal matches these filters." Title case only for proper nouns (insurer names, "Demo Motors Insurance Broking", "Ria").
- No exclamation marks, no emoji, no slang, no "Oops", no "Uh oh", no "Ta-da". No marketing adjectives ("seamless", "powerful").
- Use "person" / "team member", not "agent" for staff. Use "owner" for the customer. Use "assistant" for Ria. "Simulated" only where the label belongs.
- Numbers: money `₹14,210` (Indian grouping, no decimals); percentages whole `69%`; durations `4 min 12 s`, `5 h 20 min`, `6.0 days`; counts `23 of 59`; times `5:45 pm`, with seconds only where the strip/table already shows them; dates `30 Nov 2026`; ranges `10 Dec 2026 to 9 Dec 2027`.
- Phone numbers are always masked (`+91 ••••••••101`); registrations masked until engaged (`DL3C••1234`); policy numbers start `DEMO-`; IDs and actions in mono.
- Relative dates in tables: "in 12 days", "ended 12 days ago", "ends today". Never "12d".
- The exact strings below are pinned by tests and the demo script. Never paraphrase, shorten or hide them:
  - "Demo. Sample data. No real messages, payments or policies."
  - "Sample data"
  - "Send a reminder to start the clock."
  - "Reminder to policy:" and "First reply to policy:"
  - "Simulated channel"
  - "Automated renewal assistant"
  - "Mock v2.0 adapter. No real system called."
  - "Proposed, not in this demo"
  - "entered by you, not measured"
  - "stand-in for v2.0"
  - "sample history"
  - "Prices: sample rate card (stand-in for v2.0)"
  - "Issuance: simulated (stand-in for v2.0)"
  - "Source: v2.0 adapter (mock file)"
  - "No consent, not contacted"
- Microcopy:

| Situation | Copy |
|---|---|
| Loading (first paint) | skeleton; if text is unavoidable: "Loading..." |
| Console empty handoffs | "No conversation needs a person right now." |
| Book no match | "No renewal matches these filters." |
| No dealers | "No dealer data yet." |
| No insurer choices | "No owner has chosen an insurer yet." |
| No messages | "No messages yet." |
| Chat empty | "No messages yet. The first reminder is sent from the operations console." |
| Server unreachable | "Cannot reach the demo server. Trying again..." |
| Server error | "The demo server had a problem. Please try again." |
| Generic failure | "Something went wrong." (no exclamation) |
| Retry | "Try again" |
| Baseline saved | "Saved." |
| Baseline invalid | "Keep it to 40 characters or fewer." |
| Reset running | "Resetting the demo. This takes a few seconds..." |
| Reset done | "The demo is reset." |
| Composer placeholder | "Type a message" |
| Character count | "1840/2000" |
| Send pending | "Sending..." |
| Send failed | "Not sent" |
| Sheet title | the list's own label; default "Options" |
| Drawer close | "Close" |
| Phone header | "Ria" / "Automated renewal assistant" |
| Owner switcher | "Viewing as" |

- Do not invent a promise ("instant policy", "guaranteed lowest"). The demo's truthful labels are the brand.

---

## 8. Handoff

### 8.1 Ownership

| File | Owner | Notes |
|---|---|---|
| `docs/ui-design-system.md` | Designer | This spec. Changes go through the designer. |
| `web/css/base.css` | Designer | Tokens, primitives, banner, brand, split shell, login layout, chat primitives. No page layout. |
| `web/console.html`, `web/css/console.css`, `web/js/console.js`, `web/js/console-detail.js` | Dev A (console) | Implement the console blueprints and component states. Do not rename pinned ids. |
| `web/login.html` | Dev A | Markup only; base.css carries the card. |
| `web/phone.html`, `web/css/phone.css`, `web/js/phone.js` | Dev B (phone) | Light theme, header/owner bar, chat, composer, sheet. |
| `web/index.html` | Dev B | Split shell markup (labels, pane heads); base.css carries the shell. |
| `app/payments/page.py` | Dev B | Inline CSS only; light payment card, exact labels, no card details. |

Both devs may add wrapper classes in their own files; neither edits `base.css` or this document. If a token is missing, ask the designer; do not fork the palette.

### 8.2 Class inventory (`base.css`)

**Foundations / utilities**: `.theme-light`, `.theme-dark`, `.visually-hidden`, `.muted`, `.mono`, `.num`, `.nowrap`, `.truncate`, `.sim-label`, `.stack`, `.cluster`, `.grid-cards`, `.divider`, `.scroll-x`, `.skip-link`, `.placeholder`.

**Brand / banner**: `.demo-banner`, `.brand-lockup`, `.hd-mark`, `.brand-text`, `.brand-name`, `.brand-partner`.

**Buttons / forms**: `.btn`, `.btn-primary`, `.btn-secondary`, `.btn-ghost`, `.btn-danger`, `.btn-small`, `.btn-icon`, `.btn-block`, `.is-loading`, `.linkish`, `.field`, `.field-label`, `.field-hint`, `.field-error`, `.input`, `.input--sm`, `.textarea`, `.form-error`.

**Surfaces**: `.card`, `.panel`, `.panel-head`, `.panel-title`, `.panel-note`, `.panel-actions`, `.panel-body`, `.panel-foot`, `.metric`, `.metric-grid`, `.metric-tile`, `.metric-label`, `.metric-value`, `.metric-sub`, `.code-block`.

**Data**: `.table-wrap`, `.table`, `.table--compact`, `.table--fixed`, `.table--sticky`, `.table-empty`, `.badge`, `.badge-ok`, `.badge-warn`, `.badge-danger`, `.badge-info`, `.badge-outline`, `.badge-neutral`, `.badge-dot`, `.status`, `.status-dot`, `.chip`, `.chip-group`, `.funnel`, `.funnel-row`, `.funnel-label`, `.funnel-count`, `.funnel-rate`, `.funnel-track`, `.funnel-fill`.

**Navigation**: `.tabs`, `.tabs--line`, `.tabs--segmented`, `.tab`, `.nav`, `.nav-item`, `.nav-label`, `.nav-section`, `.stepper`, `.stepper-step`, `.stepper-dot`, `.stepper-label`, `.stepper-time`, `.stepper--vertical`, `.stepper--compact`, `.is-done`, `.is-current`.

**Feedback**: `.notice`, `.notice--ok/warn/danger/info`, `.notice-title`, `.notice-text`, `.toast`, `.toast--danger`, `.skeleton`, `.skeleton--text/title/metric`, `.empty`, `.empty-title`, `.empty-text`, `.empty-action`.

**Overlays**: `.drawer`, `.drawer-backdrop`, `.drawer-panel`, `.drawer-head`, `.drawer-title`, `.drawer-close`, `.drawer-body`, `.drawer-foot`, `.drawer.is-closing`, `.sheet`, `.sheet-backdrop`, `.sheet-panel`, `.sheet-grip`, `.sheet-head`, `.sheet-title`, `.sheet-close`, `.sheet-rows`, `.sheet-row`, `.sheet-row-title`, `.sheet-row-desc`.

**Chat / phone**: `.chat`, `.chat-day`, `.msg`, `.msg-in`, `.msg-out`, `.msg-out-owner`, `.bubble`, `.bubble-text`, `.bubble-label`, `.bubble-meta`, `.bubble-tag`, `.msg-pending`, `.msg-failed`, `.typing`, `.typing-dot`, `.controls`, `.ctl`, `.ctl-mark`, `.doc`, `.doc-icon`, `.doc-name`, `.doc-sub`, `.quick-replies`, `.quick-reply`, `.composer`, `.composer-box`, `.composer-input`, `.composer-count`, `.composer-send`, `.owner-switcher`, `.owner-label`.

**Header / modes**: `.modes`, `.mode`, `.mode-label`, `.mode-text`, `.modes--compact`, `.con-notice` (legacy alias).

**Layout / shell**: `.split-page`, `.split`, `.split-pane`, `.split-phone`, `.split-console`, `.split-pane-head`, `.split-label`, `.split-note`, `.centered`, `.login-card`, `.login-title`, `.login-note`, `.login-foot`.

**Legacy aliases in CSS** (for migration only): `.bar-track`, `.bar-fill`, `.stagebar-track`, `.stagebar-fill`, `.field > span`, `.tab.is-active`, `.nav-item.is-active`, legacy message-row classes are page-owned.

### 8.3 Hard constraints

- Only `docs/ui-design-system.md` and `web/css/base.css` are the designer's files. Do not edit `docs/demo-script.md`, tests, app code, page CSS or JS in this pass beyond the handoff above.
- Keep these ids and strings possible without rename (tests pin them): `hdr-modes`, `this-renewal`, `funnel`, `tat`, `needs-person`, `book`, `detail`, `tab-integration`, `dealers`, `insurer-mix`, `tab-audit`, `owner-switcher`, `chat`, `composer`; the exact strings in Section 7; the footer modes labels.
- Banner visible on every page; exactly once in the split (`html.embedded` hides the copies inside the iframes).
- No external URLs, `@import`, web fonts, images, CDNs or data from outside the app. System stacks only. The demo works offline.
- No gradients, glassmorphism, glow, emoji, decorative illustration or third-party product names in the UI.
- All data is synthetic. Never write real-looking phone numbers or emails; never hard-code this developer's machine paths or any secret. Insurer names from the data panel are fine.
- Accessibility: AA contrast on both themes, visible focus on every interactive element, keyboard operation, reduced motion.
- Preserve the exact existing demo strings. If a label is currently missing from a page (for example "Automated renewal assistant" in `phone.html`), restore it as part of the dev pass rather than paraphrasing it.

### 8.4 Self-verification checklist (both devs)

1. `grep -n "url(\|@import\|http" web/css/console.css web/css/phone.css web/*.html` returns nothing external. No `<img>`.
2. No raw hex or arbitrary px in page CSS: only `var(--token)`. Exceptions: 1px borders, 0, 100%, and the documented split widths.
3. Tab through each page. Every focus stops on a visible 2px ring; the drawer and sheet trap focus and return it.
4. At 1440, 1024, 768, 560 (split pane) and 390 (phone): no horizontal page scroll, no clipped text, no stepper wrapping into an ambiguous 3+3 at 560.
5. The six modes are fully readable at 240px sidebar and in the compact footer. Nothing is ellipsised.
6. The demo banner appears once on the split and once on each standalone page; the iframe copies are hidden.
7. Send reminder, baseline save, reset, takeover, reply, hand back, owner switch, choose/pay, sheet, and quick replies all work with keyboard and mouse; disabled/loading states are visible.
8. Poll every 2s (console) and 1s (phone) while watching: no layout jump, no lost focus, no lost half-typed text, no repeated animation.
9. Reduced motion: every transition is instant, typing dots static, no skeleton pulse.
10. Run `pytest tests/test_console_page.py tests/test_phone_page.py tests/test_labels.py tests/test_foundation.py` and the UI smoke test. Check the exact strings in Section 7 by grep.
11. Walk the demo script once at 1280 x 800: reset, Rohan's reminder, phone options, free text, detail, tool calls, choose, pay, receipt, strip stop, close drawer, funnel/issued, integration write-back, Ananya handoff, Isha refusal, dealer table, audit, integration pilot.
