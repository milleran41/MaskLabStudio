from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any


APP_FOLDER_NAME = "MaskLabStudio"


def user_documents_dir() -> Path:
    user_profile = os.environ.get("USERPROFILE")
    if user_profile:
        return Path(user_profile) / "Documents"
    return Path.home() / "Documents"


def user_project_dir() -> Path:
    return user_documents_dir() / APP_FOLDER_NAME


def mask_library_dir() -> Path:
    return user_project_dir() / "Masks"


def mockup_library_dir() -> Path:
    return user_project_dir() / "Mockups"


def transfer_dir() -> Path:
    return user_project_dir() / "Transfers"


def ensure_mask_library_dir() -> Path:
    folder = mask_library_dir()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def ensure_mockup_library_dir() -> Path:
    folder = mockup_library_dir()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def ensure_transfer_dir() -> Path:
    folder = transfer_dir()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def safe_file_stem(value: str, fallback: str = "mask") -> str:
    cleaned = "".join(char if char.isalnum() or char in ("-", "_") else "_" for char in value)
    cleaned = "_".join(part for part in cleaned.split("_") if part)
    return cleaned or fallback


def unique_png_path(folder: Path, stem: str) -> Path:
    safe_stem = safe_file_stem(stem)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = folder / f"{safe_stem}_{timestamp}.png"
    counter = 2
    while candidate.exists():
        candidate = folder / f"{safe_stem}_{timestamp}_{counter}.png"
        counter += 1
    return candidate


def unique_folder_path(folder: Path, stem: str) -> Path:
    safe_stem = safe_file_stem(stem)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = folder / f"{safe_stem}_{timestamp}"
    counter = 2
    while candidate.exists():
        candidate = folder / f"{safe_stem}_{timestamp}_{counter}"
        counter += 1
    return candidate


def write_metadata(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
