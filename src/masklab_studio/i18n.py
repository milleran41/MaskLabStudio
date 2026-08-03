from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict, Iterable, Tuple


class LanguageCatalog:
    def __init__(self, folder: Path | None = None) -> None:
        self.folder = folder or self._default_folder()
        self._languages: Dict[str, Dict[str, str]] = {}
        self.load()

    def _default_folder(self) -> Path:
        source_folder = Path(__file__).with_name("languages")
        if source_folder.exists():
            return source_folder
        bundle_root = getattr(sys, "_MEIPASS", None)
        if bundle_root:
            bundled_folder = Path(bundle_root) / "masklab_studio" / "languages"
            if bundled_folder.exists():
                return bundled_folder
        return source_folder

    def load(self) -> None:
        self._languages.clear()
        if not self.folder.exists():
            return
        for path in sorted(self.folder.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
            except Exception:
                continue
            code = str(data.get("language_code") or path.stem)
            strings = data.get("strings", {})
            if isinstance(strings, dict):
                self._languages[code] = {str(k): str(v) for k, v in strings.items()}

    def default_code(self) -> str:
        if "ru" in self._languages:
            return "ru"
        if "en" in self._languages:
            return "en"
        return next(iter(self._languages), "ru")

    def text(self, language: str, key: str, fallback: str | None = None) -> str:
        if language in self._languages and key in self._languages[language]:
            return self._languages[language][key]
        if "en" in self._languages and key in self._languages["en"]:
            return self._languages["en"][key]
        return fallback if fallback is not None else key

    def language_name(self, code: str) -> str:
        return self.text(code, "language_name", code)

    def options(self) -> Iterable[Tuple[str, str]]:
        return sorted(
            ((code, self.language_name(code)) for code in self._languages),
            key=lambda item: item[1].lower(),
        )
