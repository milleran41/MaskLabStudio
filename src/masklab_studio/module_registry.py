from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List


STUDIO_ROOT = Path(__file__).resolve().parents[2]
GH_ROOT = STUDIO_ROOT.parent
RESEARCH_ROOT = GH_ROOT / "MaskLab_research" / "repos"
CURRENT_MASKLAB = GH_ROOT / "MaskLab" / "MaskLabNext.exe"


@dataclass(frozen=True)
class ModuleAction:
    title_key: str
    kind: str
    target: str = ""


@dataclass(frozen=True)
class ModuleDefinition:
    module_id: str
    title_key: str
    subtitle_key: str
    description_key: str
    status_key: str
    accent: str
    actions: List[ModuleAction] = field(default_factory=list)
    research_paths: List[str] = field(default_factory=list)

    def resolved_research_paths(self) -> List[Path]:
        paths: List[Path] = []
        for item in self.research_paths:
            path = RESEARCH_ROOT / item
            if path.exists():
                paths.append(path)
        return paths


def default_modules() -> List[ModuleDefinition]:
    return [
        ModuleDefinition(
            module_id="background",
            title_key="module_background_title",
            subtitle_key="module_background_subtitle",
            description_key="module_background_description",
            status_key="module_background_status",
            accent="#198754",
            actions=[
                ModuleAction("action_open_workspace", "internal"),
                ModuleAction("action_open_research", "folder", "background"),
                ModuleAction("action_open_old_prototype", "prototype"),
            ],
            research_paths=[
                "background/rembg",
                "background/withoutbg",
                "background/rembg-web",
            ],
        ),
        ModuleDefinition(
            module_id="masks",
            title_key="module_masks_title",
            subtitle_key="module_masks_subtitle",
            description_key="module_masks_description",
            status_key="module_masks_status",
            accent="#0d6efd",
            actions=[
                ModuleAction("action_open_workspace", "internal"),
                ModuleAction("action_open_mask_library", "mask_library"),
                ModuleAction("action_open_research", "folder", "masks"),
            ],
            research_paths=[
                "masks/segment-anything",
                "masks/a-person-mask-generator",
            ],
        ),
        ModuleDefinition(
            module_id="mockups",
            title_key="module_mockups_title",
            subtitle_key="module_mockups_subtitle",
            description_key="module_mockups_description",
            status_key="module_mockups_status",
            accent="#6f42c1",
            actions=[
                ModuleAction("action_open_workspace", "internal"),
                ModuleAction("action_open_research", "folder", "mockup-warp"),
            ],
            research_paths=[
                "mockup-warp/fabric.js",
                "mockup-warp/perspective.js",
                "mockup-warp/glfx.js",
            ],
        ),
        ModuleDefinition(
            module_id="export",
            title_key="module_export_title",
            subtitle_key="module_export_subtitle",
            description_key="module_export_description",
            status_key="module_export_status",
            accent="#fd7e14",
            actions=[
                ModuleAction("action_open_workspace", "internal"),
            ],
        ),
        ModuleDefinition(
            module_id="research",
            title_key="module_research_title",
            subtitle_key="module_research_subtitle",
            description_key="module_research_description",
            status_key="module_research_status",
            accent="#495057",
            actions=[
                ModuleAction("action_open_research_root", "folder", ""),
            ],
        ),
    ]


def module_map() -> Dict[str, ModuleDefinition]:
    return {module.module_id: module for module in default_modules()}


def iter_modules() -> Iterable[ModuleDefinition]:
    return default_modules()
