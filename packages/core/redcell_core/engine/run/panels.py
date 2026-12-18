"""Panel hints: tell the console which panel has become worth showing to the operator."""

from __future__ import annotations

import json

from ...logs import get_logger

PANEL_HINT = "panel_hint"


def panel_hint_text(panel: str, reason: str) -> str:
    return json.dumps({"panel": panel, "reason": reason})


class PanelHintMixin:
    async def _hint_panel(self, panel: str, reason: str) -> None:
        hinted = getattr(self, "_hinted_panels", None)
        if hinted is None:
            hinted = self._hinted_panels = set()
        if panel in hinted:
            return
        hinted.add(panel)
        try:
            await self._event("orchestrator", PANEL_HINT, panel_hint_text(panel, reason))
        except Exception:
            hinted.discard(panel)
            get_logger("engine.runner").warning("could not emit panel hint %s for run %s",
                                                panel, getattr(self, "run_id", ""))
