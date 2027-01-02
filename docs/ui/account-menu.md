# Account menu

Notes on the bottom-of-sidebar account line and its dropdown.
- It shows the signed-in username and role from auth.me.
- Clicking it opens a dropdown that pops upward.
- The dropdown has Settings, Toggle theme, and Sign out.
- Menu icons are right aligned and muted.
- The useMe hook reads the current user with react-query.
- The dropdown closes on outside click and Escape.
- Settings navigates to the settings page.
- Sign out logs out and returns to the overview.
- The notifications row is added with the notifications feature.
- The account line is the dropdown trigger.
- The menu keeps its existing pop animation and our colors.
- The username falls back to admin when me is loading.
- The role falls back to operator when me is loading.
- The account line stays a single row with the caret.
- Styles and colors are unchanged from the console theme.
- The account line sits at the bottom of the sidebar.
