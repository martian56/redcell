# Sessions page actions

Notes on where primary actions live in the console and why the Sessions
screen exposes a single New session entry point.
- showNew in DashboardShell gates the header button to the two list screens.
- A screen should present one primary call to action, not two identical ones.
- Duplicate CTAs split attention and make the active action ambiguous.
- The Sessions page keeps its Status and Type filters as its own local controls.
- Filters are page-scoped state; the primary action is shell-scoped.
- Removing the in-content button leaves the filter row left aligned by default.
- The header button and the command palette both route to /new; /sessions/new redirects there.
- Keeping one entry point simplifies future mobile layouts.
- On mobile the primary action moves into the compact top bar.
- A single source of truth for the New session action reduces drift.
- SessionRow still navigates to a session on open.
- The regression test asserts the page renders no New session button.
- The regression test asserts both filters remain present.
- Header ownership keeps the action visible across list screens.
- Consistency between Overview and Sessions comes from the shared header.
- The console header owns the primary New session action on /overview and /sessions.
