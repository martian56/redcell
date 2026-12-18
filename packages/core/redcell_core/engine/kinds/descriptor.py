from __future__ import annotations

from dataclasses import dataclass, field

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

    def executor_system(self, name: str, objective: str) -> str:
        return assemble(EXECUTOR, self.executor_sections, ExecutorContext(name, objective), self._own)
