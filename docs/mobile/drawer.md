# Mobile overflow drawer

Notes on the slide-in drawer that holds secondary navigation and account
actions on mobile.

- The drawer holds Servers, Proxies, and Settings.
- The drawer also holds the version and update-available control.
- The drawer also holds the theme toggle and sign out.
- It reuses SECONDARY_NAV from the shared nav module.
- It reuses the shell sign-out, theme, version, and update handlers.
- Escape closes the drawer.
- Tapping the backdrop closes the drawer.
- Body scroll is locked while the drawer is open.
- Selecting a destination closes the drawer and navigates.
- The drawer slides in from the left edge.
- The slide animation is disabled under prefers-reduced-motion.
- The panel pads around the safe-area insets.
- Each row honors the 44px minimum touch target.
- The drawer sits above the bottom bar and below modal dialogs.
- The update control opens the progress dialog and closes the drawer.
- The More tab in the bottom bar opens the overflow drawer.
