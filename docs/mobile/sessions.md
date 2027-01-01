# Mobile Sessions and New Session

Notes on the mobile card list and the stacked New Session layout.

- Each session renders as a card instead of a table row.
- SessionRow cells carry data-label attributes for the card labels.
- The tbl-cards class opts a session table into the card layout.
- Overview reuses SessionRow so its recent sessions also become cards.
- The session name and client form the card title.
- Each remaining cell shows its label on the left and value on the right.
- The card layout overrides the horizontal scroll fallback.
- The filter row wraps when it runs out of width.
- New session opens the start view, one centered composer at full width.
- Paired form rows collapse from two columns to one on mobile.
- A planning session opens on the Chat tab, with Session settings as its own tab.
- Form fields span the full width with comfortable spacing.
- The desktop tables and two column form are unchanged.
- All Sessions rules are scoped to the 768px media query.
- Cards read top to bottom like a mobile list.
- The Sessions list becomes a stacked card list on mobile.
