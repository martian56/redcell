# Mobile bottom tab bar

Notes on the native-style bottom navigation for the mobile console.

- Overview, Sessions, Findings, and Reports are the primary tabs.
- The bar is display:none on desktop, so the PC layout is unaffected.
- It becomes a fixed bottom bar only inside the 768px media query.
- Nav data and icons live in a shared nav module used by both navs.
- The sidebar and the mobile nav read the same PRIMARY_NAV source.
- The drawer in the next PR reuses SECONDARY_NAV from the same module.
- Each tab is a NavLink so the active state follows the router.
- The active tab is tinted with the accent color.
- Tabs stack an icon over a small label for a compact touch target.
- Each tab honors the 44px minimum touch target.
- The bar reserves height with --rc-bottom-nav-h.
- The bar pads its bottom with the safe-area inset.
- The scroll body gets bottom padding so content clears the bar.
- The bar sits below modals so dialogs still cover it.
- Secondary destinations remain reachable until the sidebar is hidden.
- The bottom tab bar shows the primary destinations on mobile.
