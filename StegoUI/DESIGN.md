# Design System: StegoUI

Authored via the stitch-utilities `taste-design` skill methodology; applied to
`index.html` by hand (vanilla CSS — no Stitch MCP connected in this
environment). This file is the source of truth for StegoUI's visual language.

## 1. Visual Theme & Atmosphere

A precision instrument for hiding data in plain sight. The interface is a
darkroom workbench: near-black zinc surfaces, hairline structure, one jade
signal color reserved for actions and confirmations. Density is balanced
(5/10) — a tool, not a gallery. Variance is offset-asymmetric (5/10): a fixed
control rail on the left, a fluid output stage on the right. Motion is fluid
CSS (5/10): weighty eased reveals, tactile presses, one slow perpetual pulse
in the empty state — nothing decorative for its own sake.

## 2. Color Palette & Roles

- **Void** (#09090B) — page background; zinc-950 depth, never pure black
- **Panel** (#131316) — cards, control rail, output stage fill
- **Panel Raised** (#1A1A1F) — active segmented buttons, inputs, hover fills
- **Hairline** (rgba(244,244,245,0.08)) — 1px structural borders everywhere
- **Signal White** (#F4F4F5) — primary text and headings
- **Muted Zinc** (#A1A1AA) — secondary text, captions, metadata (7:1 on Panel)
- **Jade Signal** (#2EB88A) — the single accent: primary buttons, links,
  focus rings, success. Saturation ~60%, deliberately not blue/purple/neon
- **Ink on Jade** (#062017) — text on jade fills (6.5:1)
- **Alert Coral** (#F87171) — error state text only (6.7:1 on Panel)

Max one accent. No gradients, no glows, no warm/cool gray mixing.

## 3. Typography Rules

- **Display/UI:** Outfit — 600/700 for the wordmark and headings, 400/500 for
  controls; track-tight at display sizes, hierarchy through weight not size
- **Mono:** JetBrains Mono — filenames, stats lines, capacity numbers,
  recovered text, footer. Data always reads as data
- **Fallbacks:** system-ui stack (page must work offline)
- **Type scale (4 steps, ≥1.25 ratio):** 12px micro (mono captions, hints,
  section labels, feedback), 15px body/UI (controls, copy), 19px recovered
  text, clamp(24–30px) wordmark
- **Banned:** Inter; any serif — this is a software tool

## 4. Component Stylings

- **Primary button (.go):** flat jade fill, Ink-on-Jade text, generous 44px+
  target; hover brightens one step; active presses down 1px (translate only);
  disabled shows a working shimmer, no spinners
- **Segmented controls (.seg):** hairline-bordered pills on Void; active =
  Panel Raised fill + Signal White text + jade hairline; never a heavy fill
- **Dropzones (.drop):** 1.5px dashed hairline on Panel Raised; hover/focus
  border turns jade; loaded state shows the thumbnail + filename in mono
- **Results:** hairline-bordered images, mono captions beneath, jade download
  links; sections reveal with a rise-and-fade
- **Empty states:** composed dot-matrix panel (bits waiting to be written)
  with one instructive line — never bare "no data"
- **Errors:** inline Alert Coral line under the action button

## 5. Layout Principles

Asymmetric workbench: fixed 380px control rail (left) + fluid output stage
(right), 1200px max-width container, left-aligned header with the mode
switcher on the opposing end. CSS Grid throughout. Single-column collapse
below 900px; no horizontal scroll at any width. Touch targets ≥44px.
Headline scales with clamp(). Every element owns its space — no overlaps.

## 6. Motion & Interaction

One easing: cubic-bezier(0.22, 1, 0.36, 1), 200–450ms. Results rise 8px and
fade in, image pairs stagger 80ms. Buttons compress 1px on press. The empty
state's dot matrix breathes on a slow 6s opacity loop (the only perpetual
motion). Transforms and opacity only — nothing animates layout.

## 7. Anti-Patterns (Banned)

No emojis. No Inter. No serifs. No pure #000000. No neon/outer glows. No
gradient text. No purple/blue "AI" accents. No circular spinners. No
3-equal-card rows. No fabricated metrics — every number shown is measured by
the backend. No filler copy ("Scroll to explore", "Elevate", "Seamless").
No overlapping elements. No custom cursors.
