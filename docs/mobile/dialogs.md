# Mobile dialogs and overlays

Notes on how modals present as sheets on mobile.

- The Dialog primitive becomes a full-width bottom sheet.
- The bottom sheet has rounded top corners and safe-area padding.
- New run, Add server, and Add proxy use the Dialog primitive.
- The Settings dialogs also use the Dialog primitive.
- The overlay and modal family goes full width on mobile.
- The command palette anchors to the top of the screen.
- The update progress panel anchors to the bottom.
- Tall sheets scroll inside themselves with a max height.
- The panel max width override beats the inline desktop width.
- Backdrop dismiss and Escape still close the sheets.
- All dialog rules are scoped to the 768px media query.
- Desktop modals keep their centered presentation.
- The palette keeps its search first layout at the top.
- Sheets pad around the bottom safe-area inset.
- Sheets read as native mobile panels.
- Modals present as sheets on mobile instead of centered boxes.
