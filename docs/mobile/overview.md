# Mobile Overview page

Notes on how the Overview reflows on mobile.

- The chart and severity cards stack to a single column.
- The page padding tightens on small screens.
- Wide tables scroll horizontally within their card.
- Horizontal table scroll keeps the page from scrolling sideways.
- Per-page card layouts replace the scroll fallback later.
- The severity bars keep their full width when stacked.
- The cumulative findings chart fits the viewport width.
- KPI values stay legible at the narrower tile width.
- The Recent sessions table becomes cards once SessionRow is responsive.
- All Overview rules are scoped to the 768px media query.
- The desktop Overview grid is unchanged.
- Two column sections become one column on mobile.
- The wrap container drops its desktop padding on mobile.
- Cards remain full width with comfortable inner spacing.
- The layout reads top to bottom like a mobile dashboard.
- KPI tiles collapse from four across to a 2x2 grid on mobile.
