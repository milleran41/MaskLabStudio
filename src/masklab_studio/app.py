from __future__ import annotations

import os
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from . import __version__
from .i18n import LanguageCatalog
from .module_registry import CURRENT_MASKLAB, RESEARCH_ROOT, ModuleDefinition, iter_modules
from .modules import BackgroundWorkspace, MaskWorkspace, MockupWorkspace, ModuleWorkspace
from .project_store import ensure_mask_library_dir


PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = PROJECT_ROOT / "workspace"


class StudioApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.languages = LanguageCatalog()
        self.language = self.languages.default_code()
        self.modules = list(iter_modules())
        self.selected_module = self.modules[0]
        self.module_buttons: dict[str, tk.Canvas] = {}
        self.workspace_windows: dict[str, tk.Toplevel] = {}

        self.title(self.t("title"))
        self.geometry("1240x760")
        self.minsize(1050, 650)

        self.configure(bg="#eef1f4")
        self._setup_style()
        self._build()
        self.select_module(self.selected_module)

    def t(self, key: str) -> str:
        return self.languages.text(self.language, key, key)

    def _setup_style(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Root.TFrame", background="#eef1f4")
        style.configure("Panel.TFrame", background="#ffffff")
        style.configure("Card.TFrame", background="#ffffff")
        style.configure("TLabel", font=("Segoe UI", 10))
        style.configure("Title.TLabel", font=("Segoe UI", 24, "bold"), background="#eef1f4")
        style.configure("Subtitle.TLabel", font=("Segoe UI", 10), background="#eef1f4", foreground="#59636e")
        style.configure("PanelTitle.TLabel", font=("Segoe UI", 15, "bold"), background="#ffffff")
        style.configure("PanelText.TLabel", background="#ffffff", foreground="#46505a")
        style.configure("Muted.TLabel", background="#ffffff", foreground="#6a737d")
        style.configure("Action.TButton", padding=(12, 8), font=("Segoe UI", 10))
        style.configure("Small.TButton", padding=(8, 5), font=("Segoe UI", 9))

    def _build(self) -> None:
        root = ttk.Frame(self, style="Root.TFrame", padding=18)
        root.pack(fill=tk.BOTH, expand=True)

        top = ttk.Frame(root, style="Root.TFrame")
        top.pack(fill=tk.X, pady=(0, 14))

        heading = ttk.Frame(top, style="Root.TFrame")
        heading.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Label(heading, text=self.t("app_name"), style="Title.TLabel").pack(anchor=tk.W)
        ttk.Label(heading, text=self.t("tagline"), style="Subtitle.TLabel").pack(anchor=tk.W)

        lang = ttk.Menubutton(top, text=self.languages.language_name(self.language))
        lang.pack(side=tk.RIGHT, padx=(10, 0))
        menu = tk.Menu(lang, tearoff=False)
        for code, name in self.languages.options():
            menu.add_command(label=name, command=lambda value=code: self.set_language(value))
        lang["menu"] = menu
        self.lang_button = lang

        content = ttk.PanedWindow(root, orient=tk.HORIZONTAL)
        content.pack(fill=tk.BOTH, expand=True)

        left = ttk.Frame(content, style="Root.TFrame")
        content.add(left, weight=3)

        self.module_grid = ttk.Frame(left, style="Root.TFrame")
        self.module_grid.pack(fill=tk.BOTH, expand=True)
        self._build_module_cards()

        right = ttk.Frame(content, style="Panel.TFrame", padding=18)
        content.add(right, weight=1)
        self.right_panel = right
        self._build_right_panel()

        bottom = ttk.Frame(root, style="Root.TFrame")
        bottom.pack(fill=tk.X, pady=(12, 0))
        self.status = tk.StringVar(value=self.t("ready"))
        ttk.Label(bottom, textvariable=self.status, style="Subtitle.TLabel").pack(side=tk.LEFT)
        ttk.Label(bottom, text=f"v{__version__}", style="Subtitle.TLabel").pack(side=tk.RIGHT)

    def _build_module_cards(self) -> None:
        for child in self.module_grid.winfo_children():
            child.destroy()
        self.module_buttons.clear()

        for index, module in enumerate(self.modules):
            row = index // 2
            col = index % 2
            frame = ttk.Frame(self.module_grid, style="Root.TFrame", padding=6)
            frame.grid(row=row, column=col, sticky="nsew")
            self.module_grid.columnconfigure(col, weight=1)
            self.module_grid.rowconfigure(row, weight=1)

            card = tk.Canvas(frame, bg="#ffffff", highlightthickness=1, highlightbackground="#d7dce2")
            card.pack(fill=tk.BOTH, expand=True)
            card.bind("<Button-1>", lambda _event, value=module: self.select_module(value))
            card.bind("<Double-Button-1>", lambda _event, value=module: self.open_module_workspace(value))
            card.bind("<Configure>", lambda _event, value=module: self.draw_card(value))
            self.module_buttons[module.module_id] = card

    def draw_card(self, module: ModuleDefinition) -> None:
        card = self.module_buttons[module.module_id]
        card.delete("all")
        width = max(card.winfo_width(), 1)
        height = max(card.winfo_height(), 1)
        selected = module.module_id == self.selected_module.module_id
        border = module.accent if selected else "#d7dce2"
        card.configure(highlightbackground=border, highlightthickness=2 if selected else 1)
        card.create_rectangle(0, 0, 10, height, fill=module.accent, outline=module.accent)
        card.create_text(
            28,
            24,
            anchor=tk.NW,
            text=self.t(module.title_key),
            fill="#1f2933",
            font=("Segoe UI", 17, "bold"),
            width=max(width - 46, 100),
        )
        card.create_text(
            28,
            62,
            anchor=tk.NW,
            text=self.t(module.subtitle_key),
            fill="#56616d",
            font=("Segoe UI", 10),
            width=max(width - 46, 100),
        )
        card.create_text(
            28,
            116,
            anchor=tk.NW,
            text=self.t(module.status_key),
            fill="#7a838d",
            font=("Segoe UI", 9),
            width=max(width - 46, 100),
        )
        card.create_text(
            width - 26,
            height - 24,
            anchor=tk.SE,
            text=self.t("double_click_hint"),
            fill="#9aa3ad",
            font=("Segoe UI", 8),
        )

    def _build_right_panel(self) -> None:
        self.detail_title = ttk.Label(self.right_panel, text="", style="PanelTitle.TLabel")
        self.detail_title.pack(anchor=tk.W)
        self.detail_subtitle = ttk.Label(
            self.right_panel, text="", style="Muted.TLabel", wraplength=320
        )
        self.detail_subtitle.pack(anchor=tk.W, pady=(4, 12))

        self.detail_description = ttk.Label(
            self.right_panel, text="", style="PanelText.TLabel", wraplength=330
        )
        self.detail_description.pack(anchor=tk.W, fill=tk.X)

        ttk.Separator(self.right_panel).pack(fill=tk.X, pady=14)

        ttk.Label(self.right_panel, text=self.t("actions"), style="PanelTitle.TLabel").pack(anchor=tk.W)
        self.actions_frame = ttk.Frame(self.right_panel, style="Panel.TFrame")
        self.actions_frame.pack(fill=tk.X, pady=(8, 4))

        ttk.Separator(self.right_panel).pack(fill=tk.X, pady=14)

        ttk.Label(self.right_panel, text=self.t("references"), style="PanelTitle.TLabel").pack(
            anchor=tk.W
        )
        self.references_frame = ttk.Frame(self.right_panel, style="Panel.TFrame")
        self.references_frame.pack(fill=tk.BOTH, expand=True, pady=(8, 0))

    def select_module(self, module: ModuleDefinition) -> None:
        self.selected_module = module
        self.detail_title.configure(text=self.t(module.title_key))
        self.detail_subtitle.configure(text=self.t(module.subtitle_key))
        self.detail_description.configure(text=self.t(module.description_key))
        self._build_actions(module)
        self._build_references(module)
        for item in self.modules:
            if item.module_id in self.module_buttons:
                self.draw_card(item)
        self.status.set(self.t(module.status_key))

    def _build_actions(self, module: ModuleDefinition) -> None:
        for child in self.actions_frame.winfo_children():
            child.destroy()
        for action in module.actions:
            ttk.Button(
                self.actions_frame,
                text=self.t(action.title_key),
                style="Action.TButton",
                command=lambda value=action: self.run_action(module, value.kind, value.target),
            ).pack(fill=tk.X, pady=(0, 6))

    def _build_references(self, module: ModuleDefinition) -> None:
        for child in self.references_frame.winfo_children():
            child.destroy()
        paths = module.resolved_research_paths()
        if not paths:
            ttk.Label(
                self.references_frame,
                text=self.t("no_references"),
                style="Muted.TLabel",
                wraplength=320,
            ).pack(anchor=tk.W)
            return
        for path in paths:
            row = ttk.Frame(self.references_frame, style="Panel.TFrame")
            row.pack(fill=tk.X, pady=(0, 6))
            ttk.Label(row, text=path.name, style="PanelText.TLabel").pack(
                side=tk.LEFT, fill=tk.X, expand=True
            )
            ttk.Button(
                row,
                text=self.t("open"),
                style="Small.TButton",
                command=lambda value=path: self.open_path(value),
            ).pack(side=tk.RIGHT)

    def run_action(self, module: ModuleDefinition, kind: str, target: str) -> None:
        if kind == "internal":
            self.open_module_workspace(module)
            return
        if kind == "prototype":
            if CURRENT_MASKLAB.exists():
                self.open_path(CURRENT_MASKLAB)
            else:
                messagebox.showinfo(self.t("app_name"), self.t("prototype_missing"))
            return
        if kind == "folder":
            path = RESEARCH_ROOT / target if target else RESEARCH_ROOT
            self.open_path(path)
            return
        if kind == "mask_library":
            self.open_path(ensure_mask_library_dir())
            return

    def open_module_workspace(self, module: ModuleDefinition) -> None:
        module_workspace = WORKSPACE_ROOT / module.module_id
        module_workspace.mkdir(parents=True, exist_ok=True)
        self.close_other_workspaces()
        if module.module_id == "background":
            window = BackgroundWorkspace(
                self,
                workspace_dir=module_workspace,
                translate=self.t,
                open_image_callback=self.open_image_in_module,
            )
            self.register_workspace(module.module_id, window)
            return
        if module.module_id == "masks":
            window = MaskWorkspace(
                self,
                workspace_dir=module_workspace,
                translate=self.t,
                open_image_callback=self.open_image_in_module,
            )
            self.register_workspace(module.module_id, window)
            return
        if module.module_id == "mockups":
            window = MockupWorkspace(
                self,
                workspace_dir=module_workspace,
                translate=self.t,
                open_image_callback=self.open_image_in_module,
            )
            self.register_workspace(module.module_id, window)
            return
        window = ModuleWorkspace(
            self,
            module_title=self.t(module.title_key),
            module_description=self.t(module.description_key),
            workspace_dir=module_workspace,
            translate=self.t,
        )
        self.register_workspace(module.module_id, window)

    def open_image_in_module(self, module_id: str, image_path: Path) -> None:
        module_workspace = WORKSPACE_ROOT / module_id
        module_workspace.mkdir(parents=True, exist_ok=True)
        if module_id == "background":
            window = BackgroundWorkspace(
                self,
                workspace_dir=module_workspace,
                translate=self.t,
                initial_image_path=image_path,
                open_image_callback=self.open_image_in_module,
            )
            self.register_workspace(module_id, window)
            self.after(450, lambda keep=window: self.settle_workspace_transfer(keep))
            return
        if module_id == "masks":
            window = MaskWorkspace(
                self,
                workspace_dir=module_workspace,
                translate=self.t,
                initial_image_path=image_path,
                open_image_callback=self.open_image_in_module,
            )
            self.register_workspace(module_id, window)
            self.after(450, lambda keep=window: self.settle_workspace_transfer(keep))
            return
        if module_id == "mockups":
            window = MockupWorkspace(
                self,
                workspace_dir=module_workspace,
                translate=self.t,
                initial_image_path=image_path,
                open_image_callback=self.open_image_in_module,
            )
            self.register_workspace(module_id, window)
            self.after(450, lambda keep=window: self.settle_workspace_transfer(keep))

    def register_workspace(self, module_id: str, window: tk.Toplevel) -> None:
        old_window = self.workspace_windows.get(module_id)
        if old_window is not None and old_window is not window:
            self.close_workspace_window(old_window)
        self.workspace_windows[module_id] = window
        window.protocol("WM_DELETE_WINDOW", lambda value=module_id, item=window: self.close_workspace(value, item))
        window.bind(
            "<Destroy>",
            lambda event, value=module_id, item=window: self.unregister_workspace(event, value, item),
            add="+",
        )

    def unregister_workspace(self, event: tk.Event, module_id: str, window: tk.Toplevel) -> None:
        if event.widget is not window:
            return
        if self.workspace_windows.get(module_id) is window:
            del self.workspace_windows[module_id]

    def close_workspace(self, module_id: str, window: tk.Toplevel) -> None:
        self.close_workspace_window(window)
        if self.workspace_windows.get(module_id) is window:
            del self.workspace_windows[module_id]

    def close_other_workspaces(self, keep: tk.Toplevel | None = None) -> None:
        for module_id, window in list(self.workspace_windows.items()):
            if keep is not None and window is keep:
                continue
            self.close_workspace(module_id, window)

    def settle_workspace_transfer(self, keep: tk.Toplevel) -> None:
        self.close_other_workspaces(keep=keep)
        self.focus_workspace(keep)

    def focus_workspace(self, window: tk.Toplevel) -> None:
        try:
            if window.winfo_exists():
                window.lift()
                window.focus_force()
        except tk.TclError:
            pass

    def close_workspace_window(self, window: tk.Toplevel) -> None:
        try:
            render_after_id = getattr(window, "render_after_id", None)
            if render_after_id is not None:
                window.after_cancel(render_after_id)
                setattr(window, "render_after_id", None)
        except tk.TclError:
            pass
        if hasattr(window, "render_pending"):
            setattr(window, "render_pending", False)
        if hasattr(window, "active_stroke_mode"):
            setattr(window, "active_stroke_mode", None)
        try:
            if window.winfo_exists():
                window.destroy()
        except tk.TclError:
            pass

    def open_path(self, path: Path) -> None:
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(path))
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])
        except Exception as exc:
            messagebox.showerror(self.t("app_name"), f"{self.t('open_failed')}\n{exc}")

    def set_language(self, language: str) -> None:
        self.language = language
        self.lang_button.configure(text=self.languages.language_name(language))
        self.title(self.t("title"))
        for module in self.modules:
            self.draw_card(module)
        self.select_module(self.selected_module)
        self.status.set(self.t("language_changed"))


def main() -> None:
    app = StudioApp()
    app.mainloop()
