# Mobile foundation notes

Rationale and mechanics of the responsive primitives introduced for the
mobile console. See DESIGN.md for the overall plan.

- Desktop CSS is never edited, so the PC layout cannot regress.
- mobile.css is imported last so its rules win at the mobile width.
- useIsMobile reads the same 768px threshold via matchMedia.
- MOBILE_MAX_WIDTH is the single source of truth for the breakpoint.
- The hook is SSR safe and no-ops when matchMedia is unavailable.
- The hook attaches one change listener and detaches it on unmount.
- Safe-area insets are exposed as --rc-safe-top and friends.
- viewport-fit=cover lets the page paint under notches and indicators.
- Fixed layers pad with the safe-area variables to clear the notch.
- --rc-bottom-nav-h reserves height for the coming bottom tab bar.
- --rc-mobile-top-h reserves height for the compact mobile top bar.
- --rc-tap-min encodes the 44px minimum touch target.
- Components branch on useIsMobile only when behavior must differ.
- Styling-only differences stay in CSS media queries, not in JS.
- The foundation ships with zero visual change on desktop or mobile.
- All mobile rules live inside a max-width 768px media query.
