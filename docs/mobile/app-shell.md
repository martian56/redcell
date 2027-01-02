# Mobile app shell

Notes on the mobile layout of the shell: hidden sidebar, compact top
bar, and edge-to-edge content.

- The shell grid collapses to a single column on mobile.
- The main card goes edge to edge with no border or radius.
- The header becomes a compact mobile top bar.
- The sidebar toggle is hidden on mobile since there is no sidebar.
- The header subtitle is hidden on mobile to save width.
- A search button in the top bar opens the command palette.
- Search stays reachable on mobile after the sidebar is hidden.
- The New session button collapses to an icon only on mobile.
- The primary destinations live in the bottom tab bar.
- The secondary destinations live in the overflow drawer.
- The top bar pads around the left safe-area inset.
- Every shell rule is scoped to the 768px media query.
- The desktop shell grid and header are unchanged.
- Content scrolls full width beneath the top bar.
- The bottom bar and top bar frame the scrollable content.
- On mobile the desktop sidebar is hidden with display none.
