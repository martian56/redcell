# Mobile responsive design

Goal: the operator console works as a mobile app on phones (bottom tab
bar, overflow drawer, reflowed pages, sheet dialogs) while the desktop
layout stays exactly as it is today.

## Core rule

Do not wrap phone rules in `@media (max-width: 768px)`, because that
misses phones held sideways (landscape). Instead, phone styling keys off
a root class (`.rc-phone`, `PHONE_CLASS`) toggled on
`document.documentElement` by `watchPhoneClass()` in
`apps/web/src/lib/useIsMobile.ts` (called at startup in
`apps/web/src/main.tsx`).

- Stylesheets: phone rules in `apps/web/src/styles/mobile.css` (imported
  last in `apps/web/src/main.tsx`) use `:where(.rc-phone)` selectors so
  they only apply on phones without adding specificity for `.rc-phone`.
  Desktop layout stays unchanged when `.rc-phone` is absent. Where
  desktop-only layout rules need to stay off phones,
  `apps/web/src/styles/design.css` scopes them with
  `:where(html:not(.rc-phone))`.
- Tailwind utilities: components use the `phone:` custom variant defined
  in `apps/web/src/styles/tokens.css` as
  `@custom-variant phone (&:where(.rc-phone *));`.
- Short landscape phones: rules that compact the layout in landscape use
  `@media (orientation: landscape) and (max-height: 500px)` together
  with `.rc-phone` (not `:where(.rc-phone)`), plus `:root.rc-phone` to
  lower `--rc-bottom-nav-h` and `--rc-mobile-top-h` to `40px`, so they
  override the base `:where(.rc-phone)` and `:root` rules. Components
  can target the same condition with the `phone-short:` variant from
  `apps/web/src/styles/tokens.css`.
- Mobile-only elements that stay mounted (`.mnav`, `.head-search`,
  `.btn-phone-icon`) are `display: none` by default and shown under
  `:where(.rc-phone)`. `MobileDrawer` only renders while open.

## Breakpoint

`isPhone()` (`apps/web/src/lib/useIsMobile.ts`) classifies the app as a
phone when either condition is true:

- Narrow viewport: `(max-width: 768px)` (`MOBILE_MAX_WIDTH = 768`).
- Touch-only device with a short screen:
  `(hover: none) and (pointer: coarse)` and a shorter screen side
  (`Math.min(screenWidth || Infinity, screenHeight || Infinity)`) of
  `540px` or less (`PHONE_MAX_SHORT_SIDE = 540`). This keeps phones on
  the phone layout when rotated wider than `768px`, while wide tablets
  and short desktop windows with a mouse stay on desktop. If both
  screen dimensions are `0` (unknown), this branch does not match.

`watchPhoneClass()` and `useIsMobile()` share `detectPhone()` (which
calls `isPhone(readPhoneEnv())`) and re-evaluate on media query
`change`, `resize`, and `orientationchange` events. Use `useIsMobile()`
only when a component must branch behavior, not just styling.

## Layers

- Safe-area insets are exposed as `--rc-safe-*` variables so fixed
  layers can pad around notches and home indicators.
- Reserved metrics: `--rc-bottom-nav-h`, `--rc-mobile-top-h`,
  `--rc-tap-min` (44px minimum touch target).
- `viewport-fit=cover` lets the page paint under the safe areas while
  the insets keep content clear of them.

## Navigation

- Desktop keeps its left sidebar.
- Mobile hides the sidebar and gains a fixed bottom tab bar with the
  primary destinations plus a More entry.
- More opens a slide-in drawer holding secondary destinations, the
  version and update control, theme toggle, and sign out.

## Pages and dialogs

- List tables reflow to stacked card lists; grids collapse to one
  column; wide tables that cannot become cards scroll horizontally
  inside their own container.
- Modal dialogs (New run, Update, Command palette) present as
  full-height bottom sheets on mobile.

## Rollout

Shipped across issues #90 through #101, one PR each, then release
v0.4.0. Each step is desktop-safe on its own so `main` stays
releasable throughout.
