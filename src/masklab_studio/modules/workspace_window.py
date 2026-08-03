from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Callable, Optional

from ..window_state import is_maximized, maximize_window, open_over_parent, restore_window


class ModuleWorkspace(tk.Toplevel):
    def __init__(
        self,
        master: tk.Tk,
        module_title: str,
        module_description: str,
        workspace_dir: Path,
        translate: Callable[[str], str],
    ) -> None:
        super().__init__(master)
        self.t = translate
        self.workspace_dir = workspace_dir
        self.input_path: Optional[Path] = None
        self.output_path: Optional[Path] = None

        self.title(module_title)
        self.geometry("920x620")
        self.minsize(760, 500)
        open_over_parent(self, master, maximize=True)

        outer = ttk.Frame(self, padding=12)
        outer.pack(fill=tk.BOTH, expand=True)

        header = ttk.Frame(outer)
        header.pack(fill=tk.X)

        ttk.Label(header, text=module_title, font=("Segoe UI", 16, "bold")).pack(anchor=tk.W)
        ttk.Label(header, text=module_description, wraplength=760, foreground="#555555").pack(
            anchor=tk.W, pady=(4, 10)
        )

        toolbar = ttk.Frame(outer)
        toolbar.pack(fill=tk.X, pady=(0, 8))
        ttk.Button(toolbar, text=self.t("load_image"), command=self.load_image).pack(side=tk.LEFT)
        ttk.Button(toolbar, text=self.t("clear_workspace"), command=self.clear_workspace).pack(
            side=tk.LEFT, padx=(6, 0)
        )
        ttk.Button(toolbar, text=self.t("save_result"), command=self.save_result).pack(
            side=tk.LEFT, padx=(6, 0)
        )
        ttk.Button(toolbar, text=self.t("open_workspace_folder"), command=self.open_workspace_folder).pack(
            side=tk.LEFT, padx=(6, 0)
        )
        self.window_size_button = ttk.Button(
            toolbar, text=self.t("normal_window"), command=self.toggle_window_size
        )
        self.window_size_button.pack(side=tk.LEFT, padx=(6, 0))
        self.after(220, self.update_window_size_button)

        body = ttk.PanedWindow(outer, orient=tk.HORIZONTAL)
        body.pack(fill=tk.BOTH, expand=True)

        canvas_frame = ttk.LabelFrame(body, text=self.t("module_preview"), padding=8)
        self.preview = tk.Canvas(canvas_frame, bg="#f3f4f6", highlightthickness=0)
        self.preview.pack(fill=tk.BOTH, expand=True)
        self.preview.bind("<Configure>", lambda _event: self.draw_placeholder())
        body.add(canvas_frame, weight=3)

        side = ttk.LabelFrame(body, text=self.t("module_pipeline"), padding=10)
        body.add(side, weight=1)

        steps = [
            self.t("pipeline_input"),
            self.t("pipeline_mask"),
            self.t("pipeline_edit"),
            self.t("pipeline_output"),
        ]
        for index, label in enumerate(steps, start=1):
            row = ttk.Frame(side)
            row.pack(fill=tk.X, pady=(0, 8))
            badge = ttk.Label(row, text=str(index), width=3, anchor="center")
            badge.pack(side=tk.LEFT)
            ttk.Label(row, text=label, wraplength=220).pack(side=tk.LEFT, fill=tk.X, expand=True)

        ttk.Separator(side).pack(fill=tk.X, pady=8)
        self.status = tk.StringVar(value=self.t("module_ready"))
        ttk.Label(side, textvariable=self.status, wraplength=240, foreground="#555555").pack(
            anchor=tk.W
        )

    def draw_placeholder(self) -> None:
        self.preview.delete("all")
        width = max(self.preview.winfo_width(), 1)
        height = max(self.preview.winfo_height(), 1)
        margin = 42
        self.preview.create_rectangle(
            margin,
            margin,
            width - margin,
            height - margin,
            outline="#c6ccd2",
            dash=(6, 4),
            width=2,
        )
        text = self.t("module_drop_hint")
        if self.input_path:
            text = f"{self.t('loaded_image')}: {self.input_path.name}"
        self.preview.create_text(
            width / 2,
            height / 2,
            text=text,
            fill="#68707a",
            font=("Segoe UI", 15),
            width=max(width - 120, 240),
        )

    def load_image(self) -> None:
        path = filedialog.askopenfilename(
            title=self.t("load_image"),
            filetypes=[
                ("Images", "*.png;*.jpg;*.jpeg;*.webp;*.bmp"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return
        self.input_path = Path(path)
        self.status.set(self.t("image_loaded_status"))
        self.draw_placeholder()

    def clear_workspace(self) -> None:
        self.input_path = None
        self.output_path = None
        self.status.set(self.t("workspace_cleared"))
        self.draw_placeholder()

    def save_result(self) -> None:
        target = filedialog.asksaveasfilename(
            title=self.t("save_result"),
            defaultextension=".png",
            filetypes=[("PNG", "*.png"), ("All files", "*.*")],
        )
        if not target:
            return
        self.output_path = Path(target)
        self.status.set(self.t("result_reserved_status"))

    def open_workspace_folder(self) -> None:
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        try:
            import os

            os.startfile(str(self.workspace_dir))
        except Exception:
            self.status.set(str(self.workspace_dir))

    def toggle_window_size(self) -> None:
        if is_maximized(self):
            restore_window(self)
        else:
            maximize_window(self)
        self.after(80, self.update_window_size_button)

    def update_window_size_button(self) -> None:
        if hasattr(self, "window_size_button"):
            key = "normal_window" if is_maximized(self) else "full_window"
            self.window_size_button.configure(text=self.t(key))
