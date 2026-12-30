from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from .base import OrchestratorContext
from .sections import EXECUTOR, ORCHESTRATOR, SECTIONS, ExecutorContext, Section, assemble, index_sections, resolve


@dataclass(frozen=True)
class Kind:
    id: str
    label: str
    orchestrator_sections: tuple[str, ...]
    executor_sections: tuple[str, ...]
    sections: tuple[Section, ...] = ()
    default_skills: tuple[str, ...] = ()
    available: bool = True
    uses_browser: bool = True
    seeds_hosts: bool = True
    mounts_source: bool = False
    exploits: bool = True
    image_setting: str = "docker_image"
    phase_names: tuple[tuple[str, str], ...] = ()
    agent_examples: tuple[str, ...] = ()
    _own: dict = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        own = index_sections(self.sections)
        shadowed = sorted(name for audience, name in own if (audience, name) in SECTIONS)
        if shadowed:
            raise ValueError(f"kind {self.id!r} redefines shared sections: {', '.join(shadowed)}")
        object.__setattr__(self, "_own", own)
        for audience, names in ((ORCHESTRATOR, self.orchestrator_sections), (EXECUTOR, self.executor_sections)):
            for name in names:
                resolve(audience, name, own)

    def orchestrator_system(self, ctx: OrchestratorContext) -> str:
        return assemble(ORCHESTRATOR, self.orchestrator_sections, ctx, self._own)

    def stored_phase(self, name: str) -> str:
        return next((stored for stored, shown in self.phase_names if shown == name), name)

    def shown_phase(self, stored: str) -> str:
        return dict(self.phase_names).get(stored, stored)

    def orchestrator_tools(self, tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [self._worded(tool) for tool in tools]

    def _worded(self, tool: dict[str, Any]) -> dict[str, Any]:
        name = tool["function"]["name"]
        if name == "set_phase" and self.phase_names:
            shown = list(dict.fromkeys(label for _, label in self.phase_names))
            tool = deepcopy(tool)
            tool["function"]["description"] = (
                "Update the phase shown on the operator's console. Phases only move forward "
                f"({' -> '.join(shown)}); call it as the work progresses.")
            tool["function"]["parameters"]["properties"]["phase"]["enum"] = shown
        elif name == "delegate" and self.agent_examples:
            tool = deepcopy(tool)
            function = tool["function"]
            function["description"] = function["description"].replace(
                "(recon, web-exploit, auth-tester, idor-hunter, etc.)", f"({', '.join(self.agent_examples)}, etc.)")
            function["parameters"]["properties"]["agent"]["description"] = (
                f"Executor name, e.g. '{self.agent_examples[0]}'.")
        return tool

    def executor_system(self, name: str, objective: str) -> str:
        return assemble(EXECUTOR, self.executor_sections, ExecutorContext(name, objective), self._own)
