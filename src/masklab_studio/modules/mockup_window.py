from __future__ import annotations

import json
import math
import tkinter as tk
import os
import time
import uuid
from urllib import request as _urlreq, error as _urlerr
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable, Optional

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageMath, ImageTk

from ..project_store import (
    ensure_mask_library_dir,
    ensure_mockup_library_dir,
    ensure_transfer_dir,
    unique_png_path,
)
from ..window_state import is_maximized, maximize_window, open_over_parent, restore_window


@dataclass
class ImageLayer:
    name: str
    image: Image.Image
    x: int
    y: int
    width: int
    height: int
    opacity: int = 100
    visible: bool = True
    mask: Optional[Image.Image] = None
    fit_to_mask: bool = False
    locked: bool = False
    is_base: bool = False
    rotation: float = 0.0
    quad: Optional[list[tuple[float, float]]] = None
    cylinder_amount: int = 0
    cylinder_light: int = 35
    label_bend: int = 0
    surface_points: Optional[list[tuple[float, float]]] = None
    mesh_points: Optional[list[tuple[float, float]]] = None
    mesh_columns: int = 0
    mesh_rows: int = 0
    mesh_fold_strength: int = 0


class ToolTip:
    def __init__(self, widget: tk.Widget, text: str) -> None:
        self.widget = widget
        self.text = text
        self.window: Optional[tk.Toplevel] = None
        widget.bind("<Enter>", self.show)
        widget.bind("<Leave>", self.hide)

    def show(self, _event: tk.Event) -> None:
        if self.window is not None or not self.text:
            return
        self.window = tk.Toplevel(self.widget)
        self.window.wm_overrideredirect(True)
        try:
            self.window.wm_attributes("-topmost", True)
        except tk.TclError:
            pass
        label = tk.Label(
            self.window,
            text=self.text,
            bg="#1f2933",
            fg="#ffffff",
            padx=8,
            pady=4,
            font=("Segoe UI", 9),
        )
        label.pack()
        self.window.update_idletasks()

        margin = 8
        gap = 10
        tip_width = self.window.winfo_reqwidth()
        tip_height = self.window.winfo_reqheight()
        screen_width = self.widget.winfo_screenwidth()
        screen_height = self.widget.winfo_screenheight()
        widget_x = self.widget.winfo_rootx()
        widget_y = self.widget.winfo_rooty()
        widget_width = self.widget.winfo_width()
        widget_height = self.widget.winfo_height()

        x = widget_x + widget_width + gap
        if x + tip_width > screen_width - margin:
            x = widget_x - tip_width - gap
        x = max(margin, min(x, screen_width - tip_width - margin))

        y = widget_y + (widget_height - tip_height) // 2
        if y < margin:
            y = widget_y + widget_height + gap
        if y + tip_height > screen_height - margin:
            y = widget_y - tip_height - gap
        y = max(margin, min(y, screen_height - tip_height - margin))

        self.window.wm_geometry(f"+{x}+{y}")

    def hide(self, _event: tk.Event) -> None:
        if self.window is not None:
            self.window.destroy()
            self.window = None


#region debug-point mockups-lag
_ML_DEBUG = os.getenv("ML_DEBUG", "").lower() in ("1", "true", "yes", "on")
_ML_DEBUG_SESSION = os.getenv("ML_DEBUG_SESSION", "mockups-lag")
_ML_DEBUG_FILE = os.getenv(
    "ML_DEBUG_FILE",
    str(Path(__file__).resolve().parents[3] / f"trae-debug-log-{_ML_DEBUG_SESSION}.ndjson"),
)
_ML_DEBUG_URL = os.getenv("ML_DEBUG_URL", "")

def _ml_dbg(event: str, data: dict) -> None:
    if not _ML_DEBUG:
        return
    payload = {
        "session": _ML_DEBUG_SESSION,
        "event": event,
        "time": time.time(),
        **data,
    }
    encoded = (json.dumps(payload) + "\n").encode("utf-8", errors="ignore")
    if _ML_DEBUG_URL:
        try:
            req = _urlreq.Request(
                _ML_DEBUG_URL.rstrip("/") + "/logs",
                data=encoded,
                headers={"Content-Type": "application/x-ndjson"},
                method="POST",
            )
            _urlreq.urlopen(req, timeout=1.2).read(0)
            return
        except Exception:
            pass
    try:
        Path(_ML_DEBUG_FILE).parent.mkdir(parents=True, exist_ok=True)
        with open(_ML_DEBUG_FILE, "ab") as fp:
            fp.write(encoded)
    except Exception:
        pass
#endregion


class MockupTemplateDialog(tk.Toplevel):
    def __init__(
        self,
        parent: tk.Toplevel,
        translate: Callable[[str], str],
        mockup_dir: Path,
        on_open: Callable[[Path], None],
    ) -> None:
        super().__init__(parent)
        self.t = translate
        self.mockup_dir = mockup_dir
        self.on_open = on_open
        self.templates = self.find_templates()
        self.preview_photo: Optional[ImageTk.PhotoImage] = None

        self.title(self.t("open_mockup_template"))
        self.geometry("720x460")
        self.minsize(620, 380)
        self.transient(parent)
        self.grab_set()

        root = ttk.Frame(self, padding=12)
        root.pack(fill=tk.BOTH, expand=True)
        root.columnconfigure(0, weight=1)
        root.columnconfigure(1, weight=2)
        root.rowconfigure(1, weight=1)

        ttk.Label(root, text=self.t("open_mockup_template"), font=("Segoe UI", 14, "bold")).grid(
            row=0, column=0, columnspan=2, sticky=tk.W, pady=(0, 10)
        )

        list_frame = ttk.Frame(root)
        list_frame.grid(row=1, column=0, sticky="nsew", padx=(0, 10))
        list_frame.rowconfigure(0, weight=1)
        list_frame.columnconfigure(0, weight=1)
        self.listbox = tk.Listbox(list_frame, activestyle="dotbox", exportselection=False)
        self.listbox.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.listbox.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.listbox.configure(yscrollcommand=scrollbar.set)

        preview_frame = ttk.LabelFrame(root, text=self.t("module_preview"), padding=10)
        preview_frame.grid(row=1, column=1, sticky="nsew")
        preview_frame.rowconfigure(0, weight=1)
        preview_frame.columnconfigure(0, weight=1)
        self.preview_label = ttk.Label(preview_frame, anchor=tk.CENTER)
        self.preview_label.grid(row=0, column=0, sticky="nsew")
        self.info_label = ttk.Label(preview_frame, foreground="#56616d", wraplength=360)
        self.info_label.grid(row=1, column=0, sticky="ew", pady=(8, 0))

        buttons = ttk.Frame(root)
        buttons.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        ttk.Button(buttons, text=self.t("open"), command=self.open_selected).pack(side=tk.LEFT)
        ttk.Button(buttons, text=self.t("choose_file"), command=self.choose_file).pack(
            side=tk.LEFT, padx=(8, 0)
        )
        ttk.Button(buttons, text=self.t("close"), command=self.destroy).pack(side=tk.RIGHT)

        for template in self.templates:
            self.listbox.insert(tk.END, template.parent.name)
        self.listbox.bind("<<ListboxSelect>>", lambda _event: self.update_preview())
        self.listbox.bind("<Double-Button-1>", lambda _event: self.open_selected())

        if self.templates:
            self.listbox.selection_set(0)
            self.update_preview()
        else:
            self.info_label.configure(text=self.t("no_mockup_templates"))

    def find_templates(self) -> list[Path]:
        if not self.mockup_dir.exists():
            return []
        templates = [
            path
            for path in self.mockup_dir.glob("*/project.json")
            if path.is_file()
        ]
        return sorted(templates, key=lambda path: path.parent.name.lower())

    def selected_template(self) -> Optional[Path]:
        selection = self.listbox.curselection()
        if not selection:
            return None
        index = int(selection[0])
        if index < 0 or index >= len(self.templates):
            return None
        return self.templates[index]

    def update_preview(self) -> None:
        template = self.selected_template()
        if template is None:
            return
        preview_path = template.parent / "preview.png"
        if not preview_path.exists():
            preview_path = template.parent / "base.png"
        try:
            preview = Image.open(preview_path).convert("RGBA")
        except Exception:
            preview = Image.new("RGBA", (280, 220), (238, 241, 244, 255))
        preview.thumbnail((360, 300), Image.Resampling.LANCZOS)
        self.preview_photo = ImageTk.PhotoImage(preview)
        self.preview_label.configure(image=self.preview_photo)
        self.info_label.configure(text=template.parent.name)

    def open_selected(self) -> None:
        template = self.selected_template()
        if template is None:
            return
        self.on_open(template)
        self.destroy()

    def choose_file(self) -> None:
        path = filedialog.askopenfilename(
            title=self.t("open_mockup_template"),
            initialdir=str(self.mockup_dir),
            filetypes=[
                ("Mockup templates", "project.json;*.json;*.png"),
                ("JSON", "*.json"),
                ("PNG", "*.png"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return
        self.on_open(Path(path))
        self.destroy()


class MockupWorkspace(tk.Toplevel):
    def __init__(
        self,
        master: tk.Tk,
        workspace_dir: Path,
        translate: Callable[[str], str],
        initial_image_path: Optional[Path] = None,
        open_image_callback: Optional[Callable[[str, Path], None]] = None,
    ) -> None:
        super().__init__(master)
        self.t = translate
        self.workspace_dir = workspace_dir
        self.open_image_callback = open_image_callback
        self.mask_library_dir = ensure_mask_library_dir()
        self.mockup_library_dir = ensure_mockup_library_dir()
        self.base_image: Optional[Image.Image] = None
        self.base_path: Optional[Path] = None
        self.active_mask: Optional[Image.Image] = None
        self.active_mask_path: Optional[Path] = None
        self.active_light_map: Optional[Image.Image] = None
        self.active_light_map_path: Optional[Path] = None
        self.active_shadow_map: Optional[Image.Image] = None
        self.active_shadow_map_path: Optional[Path] = None
        self.active_highlight_map: Optional[Image.Image] = None
        self.active_highlight_map_path: Optional[Path] = None
        self.layers: list[ImageLayer] = []
        self.selected_layer: Optional[int] = None
        self.preview_photo: Optional[ImageTk.PhotoImage] = None
        self.preview_bounds = (0, 0, 0, 0)
        self.preview_scale = 1.0
        self.drag_offset: Optional[tuple[int, int]] = None
        self.transform_mode: Optional[str] = None
        self.transform_start_pointer: Optional[tuple[int, int]] = None
        self.transform_start_layer: Optional[tuple[int, int, int, int, float]] = None
        self.transform_start_angle = 0.0
        self.resize_anchor_point: Optional[tuple[float, float]] = None
        self.resize_anchor_local: Optional[tuple[float, float]] = None
        self.resize_start_vector: Optional[tuple[float, float]] = None
        self.transform_start_quad: Optional[list[tuple[float, float]]] = None
        self.transform_start_surface: Optional[list[tuple[float, float]]] = None
        self.transform_start_mesh: Optional[list[tuple[float, float]]] = None
        self.selected_layer_polygon: list[tuple[int, int]] = []
        self.selected_layer_handle_boxes: dict[str, tuple[int, int, int, int]] = {}
        self.opacity_value = tk.IntVar(value=100)
        self.perspective_enabled = tk.BooleanVar(value=False)
        self.show_result = tk.BooleanVar(value=True)
        self.fit_preview_to_window = True
        self.preview_zoom = 1.0
        self.zoom_text = tk.StringVar(value="100%")
        self.cylinder_value = tk.IntVar(value=0)
        self.cylinder_light_value = tk.IntVar(value=35)
        self.label_bend_value = tk.IntVar(value=0)
        self.mesh_fold_value = tk.IntVar(value=0)
        self.cylinder_label = tk.StringVar(value="0%")
        self.cylinder_light_label = tk.StringVar(value="35%")
        self.label_bend_label = tk.StringVar(value="0%")
        self.mesh_fold_label = tk.StringVar(value="0%")
        self.render_after_id: Optional[str] = None
        self.preview_is_draft = False
        self.undo_stack: list[dict[str, object]] = []
        self.pending_undo_snapshot: Optional[dict[str, object]] = None
        self.slider_undo_snapshot: Optional[dict[str, object]] = None
        self.slider_adjusting = False
        self.active_slider_control: Optional[str] = None
        self.syncing_layer_controls = False
        self.base_preview_cache_size: Optional[tuple[int, int]] = None
        self.base_preview_cache_image: Optional[Image.Image] = None
        self.layer_preview_cache: dict[tuple[object, ...], Image.Image] = {}

        self.title(self.t("module_mockups_title"))
        self.geometry("1120x720")
        self.minsize(920, 560)
        open_over_parent(self, master, maximize=True)

        root = ttk.Frame(self, padding=10)
        root.pack(fill=tk.BOTH, expand=True)

        toolbar = ttk.Frame(root)
        toolbar.pack(fill=tk.X, pady=(0, 8))
        ttk.Button(toolbar, text=self.t("load_base_image"), command=self.load_base_image).pack(
            side=tk.LEFT
        )
        ttk.Button(
            toolbar,
            text=self.t("open_mockup_template"),
            command=self.open_mockup_template,
        ).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(toolbar, text=self.t("save_result"), command=self.save_result).pack(
            side=tk.LEFT, padx=(6, 0)
        )
        ttk.Separator(toolbar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=8)
        ttk.Button(toolbar, text="-", width=3, command=lambda: self.adjust_view_or_layer(0.9)).pack(
            side=tk.LEFT
        )
        ttk.Label(toolbar, textvariable=self.zoom_text, width=6, anchor=tk.CENTER).pack(
            side=tk.LEFT, padx=(4, 4)
        )
        ttk.Button(toolbar, text="+", width=3, command=lambda: self.adjust_view_or_layer(1.1)).pack(
            side=tk.LEFT
        )
        ttk.Button(toolbar, text="100%", command=self.reset_preview_zoom).pack(
            side=tk.LEFT, padx=(6, 0)
        )
        ttk.Button(toolbar, text=self.t("fit_view"), command=self.fit_preview).pack(
            side=tk.LEFT, padx=(6, 0)
        )
        ttk.Separator(toolbar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=8)
        self.undo_button = ttk.Button(
            toolbar,
            text=self.t("undo"),
            command=self.undo_last_action,
            state=tk.DISABLED,
        )
        self.undo_button.pack(side=tk.LEFT, padx=(6, 0))
        self.apply_button = ttk.Button(
            toolbar,
            text=self.t("apply_preview"),
            command=self.apply_preview,
            state=tk.DISABLED,
        )
        self.apply_button.pack(side=tk.LEFT, padx=(6, 0))
        ttk.Checkbutton(
            toolbar,
            text=self.t("show_result"),
            variable=self.show_result,
            command=self.render_preview_now,
        ).pack(side=tk.LEFT, padx=(8, 0))
        self.window_size_button = ttk.Button(
            toolbar, text=self.t("normal_window"), command=self.toggle_window_size
        )
        self.create_toolbar_menu(toolbar).pack(side=tk.RIGHT, padx=(8, 0))
        self.after(220, self.update_window_size_button)

        body = ttk.PanedWindow(root, orient=tk.HORIZONTAL)
        body.pack(fill=tk.BOTH, expand=True)

        canvas_frame = ttk.LabelFrame(body, text=self.t("module_preview"), padding=8)
        canvas_frame.rowconfigure(0, weight=1)
        canvas_frame.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(canvas_frame, bg="#eef1f4", highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        y_scroll = ttk.Scrollbar(canvas_frame, orient=tk.VERTICAL, command=self.canvas.yview)
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll = ttk.Scrollbar(canvas_frame, orient=tk.HORIZONTAL, command=self.canvas.xview)
        x_scroll.grid(row=1, column=0, sticky="ew")
        self.canvas.configure(xscrollcommand=x_scroll.set, yscrollcommand=y_scroll.set)
        self.canvas.bind("<Configure>", lambda _event: self.request_render_preview(80))
        self.canvas.bind("<ButtonPress-1>", self.begin_drag_layer)
        self.canvas.bind("<B1-Motion>", self.drag_layer)
        self.canvas.bind("<ButtonRelease-1>", self.end_drag_layer)
        self.canvas.bind("<Button-3>", self.show_canvas_layer_menu)
        body.add(canvas_frame, weight=4)

        side = ttk.Frame(body, padding=10)
        body.add(side, weight=1)

        ttk.Label(side, text=self.t("layers"), font=("Segoe UI", 12, "bold")).pack(anchor=tk.W)
        self.layers_frame = ttk.Frame(side)
        self.layers_frame.pack(fill=tk.BOTH, expand=True, pady=(8, 10))

        ttk.Separator(side).pack(fill=tk.X, pady=8)
        ttk.Label(side, text=self.t("transparency"), font=("Segoe UI", 11, "bold")).pack(
            anchor=tk.W
        )
        self.opacity_label = ttk.Label(side, text="100%")
        self.opacity_label.pack(anchor=tk.E)
        self.opacity_scale = ttk.Scale(
            side,
            from_=0,
            to=100,
            variable=self.opacity_value,
            orient=tk.HORIZONTAL,
            command=lambda _value: self.update_selected_opacity(),
        )
        self.opacity_scale.pack(fill=tk.X)
        self.opacity_scale.bind("<ButtonPress-1>", self.begin_slider_adjustment)
        self.opacity_scale.bind("<ButtonRelease-1>", self.end_slider_adjustment)

        ttk.Separator(side).pack(fill=tk.X, pady=12)
        ttk.Label(side, text=self.t("mockup_tools"), font=("Segoe UI", 11, "bold")).pack(
            anchor=tk.W
        )
        tool_row = ttk.Frame(side)
        tool_row.pack(anchor=tk.W, pady=(6, 6))
        self.icon_button(
            tool_row,
            "/_/",
            self.toggle_perspective_mode,
            self.t("perspective_tool"),
            width=4,
        ).pack(side=tk.LEFT)
        self.icon_button(
            tool_row,
            ")",
            self.enable_cylinder_tool,
            self.t("cylinder_tool"),
        ).pack(side=tk.LEFT, padx=(4, 0))
        self.icon_button(
            tool_row,
            "LBL",
            self.enable_label_wrap_tool,
            self.t("label_wrap_tool"),
            width=4,
        ).pack(side=tk.LEFT, padx=(4, 0))
        self.icon_button(
            tool_row,
            self.t("surface_button"),
            self.enable_surface_warp_tool,
            self.t("surface_tool"),
            width=5,
        ).pack(side=tk.LEFT, padx=(4, 0))
        self.icon_button(
            tool_row,
            self.t("mesh_button"),
            self.enable_mesh_warp_tool,
            self.t("mesh_tool"),
            width=5,
        ).pack(side=tk.LEFT, padx=(4, 0))
        self.icon_button(
            tool_row,
            self.t("fabric_button"),
            self.enable_fabric_tool,
            self.t("fabric_tool"),
            width=6,
        ).pack(side=tk.LEFT, padx=(4, 0))
        self.icon_button(
            tool_row,
            "[]",
            self.reset_selected_warp,
            self.t("flat_tool"),
            width=4,
        ).pack(side=tk.LEFT, padx=(4, 0))

        ttk.Label(side, text=self.t("cylinder_strength")).pack(anchor=tk.W, pady=(4, 0))
        ttk.Label(side, textvariable=self.cylinder_label).pack(anchor=tk.E)
        self.cylinder_scale = ttk.Scale(
            side,
            from_=0,
            to=100,
            variable=self.cylinder_value,
            orient=tk.HORIZONTAL,
            command=lambda _value: self.update_selected_cylinder(),
        )
        self.cylinder_scale.pack(fill=tk.X)
        self.cylinder_scale.bind("<ButtonPress-1>", self.begin_slider_adjustment)
        self.cylinder_scale.bind("<ButtonRelease-1>", self.end_slider_adjustment)
        ttk.Label(side, text=self.t("cylinder_light")).pack(anchor=tk.W, pady=(8, 0))
        ttk.Label(side, textvariable=self.cylinder_light_label).pack(anchor=tk.E)
        self.cylinder_light_scale = ttk.Scale(
            side,
            from_=0,
            to=100,
            variable=self.cylinder_light_value,
            orient=tk.HORIZONTAL,
            command=lambda _value: self.update_selected_cylinder(),
        )
        self.cylinder_light_scale.pack(fill=tk.X)
        self.cylinder_light_scale.bind("<ButtonPress-1>", self.begin_slider_adjustment)
        self.cylinder_light_scale.bind("<ButtonRelease-1>", self.end_slider_adjustment)
        ttk.Label(side, text=self.t("label_bend")).pack(anchor=tk.W, pady=(8, 0))
        ttk.Label(side, textvariable=self.label_bend_label).pack(anchor=tk.E)
        self.label_bend_scale = ttk.Scale(
            side,
            from_=-100,
            to=100,
            variable=self.label_bend_value,
            orient=tk.HORIZONTAL,
            command=lambda _value: self.update_selected_cylinder(),
        )
        self.label_bend_scale.pack(fill=tk.X)
        self.label_bend_scale.bind("<ButtonPress-1>", self.begin_slider_adjustment)
        self.label_bend_scale.bind("<ButtonRelease-1>", self.end_slider_adjustment)
        ttk.Label(side, text=self.t("mesh_folds")).pack(anchor=tk.W, pady=(8, 0))
        ttk.Label(side, textvariable=self.mesh_fold_label).pack(anchor=tk.E)
        self.mesh_fold_scale = ttk.Scale(
            side,
            from_=0,
            to=100,
            variable=self.mesh_fold_value,
            orient=tk.HORIZONTAL,
            command=lambda _value: self.update_selected_cylinder(),
        )
        self.mesh_fold_scale.pack(fill=tk.X)
        self.mesh_fold_scale.bind("<ButtonPress-1>", self.begin_slider_adjustment)
        self.mesh_fold_scale.bind("<ButtonRelease-1>", self.end_slider_adjustment)

        ttk.Separator(side).pack(fill=tk.X, pady=12)
        self.mask_status = tk.StringVar(value=self.t("no_mask_selected"))
        ttk.Label(side, textvariable=self.mask_status, wraplength=260, foreground="#56616d").pack(
            anchor=tk.W
        )

        self.status = tk.StringVar(value=self.t("load_base_first"))
        ttk.Label(root, textvariable=self.status, foreground="#56616d").pack(anchor=tk.W, pady=(8, 0))
        self.refresh_layers()
        if initial_image_path is not None:
            self.after(120, lambda: self.load_base_image_path(initial_image_path))

    def create_toolbar_menu(self, parent: ttk.Frame) -> ttk.Menubutton:
        button = ttk.Menubutton(parent, text=self.t("menu_button"))
        menu = tk.Menu(button, tearoff=False)

        file_menu = tk.Menu(menu, tearoff=False)
        file_menu.add_command(label=self.t("load_base_image"), command=self.load_base_image)
        file_menu.add_command(
            label=self.t("open_mockup_template"),
            command=self.open_mockup_template,
        )
        file_menu.add_command(label=self.t("load_mask_from_library"), command=self.load_mask)
        file_menu.add_command(label=self.t("add_image_layer"), command=self.add_image_layer)
        file_menu.add_command(label=self.t("clear_workspace"), command=self.clear_workspace)

        export_menu = tk.Menu(menu, tearoff=False)
        export_menu.add_command(label=self.t("save_result"), command=self.save_result)

        send_menu = tk.Menu(menu, tearoff=False)
        send_menu.add_command(
            label=self.t("send_to_background"),
            command=lambda: self.send_to_module("background"),
        )
        send_menu.add_command(
            label=self.t("send_to_masks"),
            command=lambda: self.send_to_module("masks"),
        )

        view_menu = tk.Menu(menu, tearoff=False)
        view_menu.add_command(label="100%", command=self.reset_preview_zoom)
        view_menu.add_command(label=self.t("fit_view"), command=self.fit_preview)
        view_menu.add_command(label=self.t("normal_window"), command=self.toggle_window_size)

        menu.add_cascade(label=self.t("menu_file"), menu=file_menu)
        menu.add_cascade(label=self.t("menu_export"), menu=export_menu)
        menu.add_cascade(label=self.t("menu_send_to"), menu=send_menu)
        menu.add_cascade(label=self.t("menu_view"), menu=view_menu)
        button.configure(menu=menu)
        return button

    def icon_button(
        self,
        parent: tk.Widget,
        text: str,
        command: Callable[[], None],
        tooltip: str,
        width: int = 3,
    ) -> ttk.Button:
        button = ttk.Button(parent, text=text, width=width, command=command)
        ToolTip(button, tooltip)
        return button

    def clone_layer_state(self, layer: ImageLayer) -> ImageLayer:
        return ImageLayer(
            name=layer.name,
            image=layer.image,
            x=layer.x,
            y=layer.y,
            width=layer.width,
            height=layer.height,
            opacity=layer.opacity,
            visible=layer.visible,
            mask=layer.mask,
            fit_to_mask=layer.fit_to_mask,
            locked=layer.locked,
            is_base=layer.is_base,
            rotation=layer.rotation,
            quad=[tuple(point) for point in layer.quad] if layer.quad is not None else None,
            cylinder_amount=layer.cylinder_amount,
            cylinder_light=layer.cylinder_light,
            label_bend=layer.label_bend,
            surface_points=[tuple(point) for point in layer.surface_points]
            if layer.surface_points is not None
            else None,
            mesh_points=[tuple(point) for point in layer.mesh_points]
            if layer.mesh_points is not None
            else None,
            mesh_columns=layer.mesh_columns,
            mesh_rows=layer.mesh_rows,
            mesh_fold_strength=layer.mesh_fold_strength,
        )

    def capture_state(self) -> dict[str, object]:
        return {
            "layers": [self.clone_layer_state(layer) for layer in self.layers],
            "selected_layer": self.selected_layer,
            "active_mask": self.active_mask,
            "active_mask_path": self.active_mask_path,
            "active_light_map": self.active_light_map,
            "active_light_map_path": self.active_light_map_path,
            "active_shadow_map": self.active_shadow_map,
            "active_shadow_map_path": self.active_shadow_map_path,
            "active_highlight_map": self.active_highlight_map,
            "active_highlight_map_path": self.active_highlight_map_path,
            "mask_status": self.mask_status.get() if hasattr(self, "mask_status") else "",
            "fit_preview_to_window": self.fit_preview_to_window,
            "preview_zoom": self.preview_zoom,
        }

    def state_signature(self, state: dict[str, object]) -> tuple[object, ...]:
        layer_signatures = []
        for layer in state.get("layers", []):
            if not isinstance(layer, ImageLayer):
                continue
            quad = None if layer.quad is None else tuple((round(x, 3), round(y, 3)) for x, y in layer.quad)
            surface = (
                None
                if layer.surface_points is None
                else tuple((round(x, 3), round(y, 3)) for x, y in layer.surface_points)
            )
            mesh = (
                None
                if layer.mesh_points is None
                else tuple((round(x, 3), round(y, 3)) for x, y in layer.mesh_points)
            )
            layer_signatures.append(
                (
                    layer.name,
                    layer.x,
                    layer.y,
                    layer.width,
                    layer.height,
                    layer.opacity,
                    layer.visible,
                    layer.fit_to_mask,
                    layer.locked,
                    layer.is_base,
                    round(layer.rotation, 3),
                    quad,
                    layer.cylinder_amount,
                    layer.cylinder_light,
                    layer.label_bend,
                    surface,
                    mesh,
                    layer.mesh_columns,
                    layer.mesh_rows,
                    layer.mesh_fold_strength,
                )
            )
        return (
            tuple(layer_signatures),
            state.get("selected_layer"),
            str(state.get("active_mask_path") or ""),
            str(state.get("active_light_map_path") or ""),
            str(state.get("active_shadow_map_path") or ""),
            str(state.get("active_highlight_map_path") or ""),
            state.get("fit_preview_to_window"),
            round(float(state.get("preview_zoom", 1.0)), 3),
        )

    def push_undo_state(self, snapshot: Optional[dict[str, object]] = None) -> None:
        snapshot = snapshot or self.capture_state()
        self.undo_stack.append(snapshot)
        if len(self.undo_stack) > 60:
            self.undo_stack.pop(0)
        self.update_undo_button()

    def push_undo_if_changed(self, snapshot: Optional[dict[str, object]]) -> None:
        if snapshot is None:
            return
        if self.state_signature(snapshot) == self.state_signature(self.capture_state()):
            return
        self.push_undo_state(snapshot)

    def clear_undo_stack(self) -> None:
        self.undo_stack.clear()
        self.pending_undo_snapshot = None
        self.slider_undo_snapshot = None
        self.update_undo_button()

    def update_undo_button(self) -> None:
        if hasattr(self, "undo_button"):
            self.undo_button.configure(state=tk.NORMAL if self.undo_stack else tk.DISABLED)

    def undo_last_action(self) -> None:
        if not self.undo_stack:
            return
        snapshot = self.undo_stack.pop()
        self.restore_state(snapshot)
        self.status.set(self.t("undo_applied"))
        self.update_undo_button()
        self.render_preview_now()

    def restore_state(self, snapshot: dict[str, object]) -> None:
        layers = snapshot.get("layers", [])
        self.layers = [
            self.clone_layer_state(layer)
            for layer in layers
            if isinstance(layer, ImageLayer)
        ]
        selected_layer = snapshot.get("selected_layer")
        self.selected_layer = selected_layer if isinstance(selected_layer, int) else None
        if self.selected_layer is not None and self.selected_layer >= len(self.layers):
            self.selected_layer = len(self.layers) - 1 if self.layers else None
        self.active_mask = snapshot.get("active_mask") if isinstance(snapshot.get("active_mask"), Image.Image) else None
        active_mask_path = snapshot.get("active_mask_path")
        self.active_mask_path = active_mask_path if isinstance(active_mask_path, Path) else None
        self.active_light_map = snapshot.get("active_light_map") if isinstance(snapshot.get("active_light_map"), Image.Image) else None
        active_light_map_path = snapshot.get("active_light_map_path")
        self.active_light_map_path = active_light_map_path if isinstance(active_light_map_path, Path) else None
        self.active_shadow_map = snapshot.get("active_shadow_map") if isinstance(snapshot.get("active_shadow_map"), Image.Image) else None
        active_shadow_map_path = snapshot.get("active_shadow_map_path")
        self.active_shadow_map_path = active_shadow_map_path if isinstance(active_shadow_map_path, Path) else None
        self.active_highlight_map = snapshot.get("active_highlight_map") if isinstance(snapshot.get("active_highlight_map"), Image.Image) else None
        active_highlight_map_path = snapshot.get("active_highlight_map_path")
        self.active_highlight_map_path = active_highlight_map_path if isinstance(active_highlight_map_path, Path) else None
        self.fit_preview_to_window = bool(snapshot.get("fit_preview_to_window", True))
        self.preview_zoom = float(snapshot.get("preview_zoom", 1.0))
        mask_status = snapshot.get("mask_status")
        if isinstance(mask_status, str) and hasattr(self, "mask_status"):
            self.mask_status.set(mask_status)
        self.normalize_layer_order()
        self.sync_selected_layer_controls()
        self.refresh_layers()

    def begin_slider_adjustment(self, _event: tk.Event) -> None:
        self.slider_adjusting = True
        self.active_slider_control = self.slider_control_name(_event.widget)
        if self.selected_editable_layer_index() is None:
            self.slider_undo_snapshot = None
            return
        self.slider_undo_snapshot = self.capture_state()

    def end_slider_adjustment(self, _event: tk.Event) -> None:
        self.apply_selected_control_values()
        self.push_undo_if_changed(self.slider_undo_snapshot)
        self.slider_undo_snapshot = None
        self.slider_adjusting = False
        self.request_render_preview(30, draft=True, fast_draft=True)
        self.active_slider_control = None

    def slider_control_name(self, widget: tk.Widget) -> Optional[str]:
        if widget is self.opacity_scale:
            return "opacity"
        if widget is self.cylinder_scale:
            return "cylinder"
        if widget is self.cylinder_light_scale:
            return "cylinder_light"
        if widget is self.label_bend_scale:
            return "label_bend"
        if widget is self.mesh_fold_scale:
            return "mesh_fold"
        return None

    def load_base_image(self) -> None:
        path = filedialog.askopenfilename(
            title=self.t("load_base_image"),
            filetypes=[("Images", "*.png;*.jpg;*.jpeg;*.webp;*.bmp"), ("All files", "*.*")],
        )
        if not path:
            return
        self.load_base_image_path(Path(path))

    def load_base_image_path(self, path: Path) -> None:
        try:
            self.base_image = Image.open(path).convert("RGBA")
        except Exception as exc:
            messagebox.showerror(self.t("app_name"), f"{self.t('image_open_failed')}\n{exc}")
            return
        self.base_path = path
        self.layers = [
            ImageLayer(
                name=self.t("base_layer"),
                image=self.base_image.copy(),
                x=0,
                y=0,
                width=self.base_image.width,
                height=self.base_image.height,
                locked=True,
                is_base=True,
            )
        ]
        self.selected_layer = 0
        self.opacity_value.set(100)
        self.opacity_label.configure(text="100%")
        self.sync_selected_layer_controls()
        self.active_mask = None
        self.active_mask_path = None
        self.active_light_map = None
        self.active_light_map_path = None
        self.active_shadow_map = None
        self.active_shadow_map_path = None
        self.active_highlight_map = None
        self.active_highlight_map_path = None
        self.mask_status.set(self.t("no_mask_selected"))
        self.load_transfer_mask_for_base(path)
        self.base_preview_cache_size = None
        self.base_preview_cache_image = None
        self.layer_preview_cache.clear()
        self.clear_undo_stack()
        self.status.set(f"{self.t('loaded_image')}: {self.base_path.name}")
        self.refresh_layers()
        self.render_preview()

    def load_transfer_mask_for_base(self, path: Path) -> None:
        if self.base_image is None:
            return
        mask_path, light_map_path, shadow_map_path, highlight_map_path = self.transfer_asset_paths_for_base(path)
        if not mask_path.exists():
            return
        try:
            mask = Image.open(mask_path).convert("L")
        except Exception:
            return
        if mask.size != self.base_image.size:
            mask = mask.resize(self.base_image.size, Image.Resampling.LANCZOS)
        if mask.getbbox() is None:
            return
        self.active_mask = mask
        self.active_mask_path = mask_path
        self.mask_status.set(f"{self.t('selected_mask')}: {mask_path.name}")
        self.load_surface_maps(light_map_path, shadow_map_path, highlight_map_path)

    def transfer_mask_path_for_base(self, path: Path) -> Path:
        mask_path, _light_map_path, _shadow_map_path, _highlight_map_path = self.transfer_asset_paths_for_base(path)
        return mask_path

    def transfer_asset_paths_for_base(
        self, path: Path
    ) -> tuple[Path, Optional[Path], Optional[Path], Optional[Path]]:
        for manifest_name in ("project.json", "transfer.json", "metadata.json"):
            manifest_path = path.parent / manifest_name
            if not manifest_path.exists():
                continue
            try:
                data = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if data.get("kind") in ("masklab-mockup-template", "masklab-mockup-transfer"):
                mask_name = str(data.get("surface_mask") or data.get("mask") or "mask.png")
                candidate = path.parent / mask_name
                if candidate.exists():
                    light_name = data.get("light_map")
                    light_path = path.parent / str(light_name) if light_name else None
                    shadow_name = data.get("shadow_map")
                    shadow_path = path.parent / str(shadow_name) if shadow_name else None
                    highlight_name = data.get("highlight_map")
                    highlight_path = path.parent / str(highlight_name) if highlight_name else None
                    return candidate, light_path, shadow_path, highlight_path
        return path.with_name(f"{path.stem}_mask.png"), None, None, None

    def load_light_map(self, path: Optional[Path]) -> None:
        self.load_surface_maps(path, None, None)

    def load_surface_maps(
        self,
        light_path: Optional[Path],
        shadow_path: Optional[Path],
        highlight_path: Optional[Path],
    ) -> None:
        self.active_light_map = self.load_surface_map_image(light_path)
        self.active_light_map_path = light_path if self.active_light_map is not None else None
        self.active_shadow_map = self.load_surface_map_image(shadow_path)
        self.active_shadow_map_path = shadow_path if self.active_shadow_map is not None else None
        self.active_highlight_map = self.load_surface_map_image(highlight_path)
        self.active_highlight_map_path = highlight_path if self.active_highlight_map is not None else None

    def load_surface_map_image(self, path: Optional[Path]) -> Optional[Image.Image]:
        if self.base_image is None or path is None or not path.exists():
            return None
        try:
            surface_map = Image.open(path).convert("L")
        except Exception:
            return None
        if surface_map.size != self.base_image.size:
            surface_map = surface_map.resize(self.base_image.size, Image.Resampling.BILINEAR)
        return surface_map

    def open_mockup_template(self) -> None:
        self.mockup_library_dir = ensure_mockup_library_dir()
        MockupTemplateDialog(
            self,
            self.t,
            self.mockup_library_dir,
            self.load_mockup_template_path,
        )

    def load_mockup_template_path(self, path: Path) -> None:
        base_path = self.resolve_mockup_template_base(path)
        self.load_base_image_path(base_path)
        self.status.set(f"{self.t('mockup_template_loaded')}: {base_path.parent.name}")

    def resolve_mockup_template_base(self, path: Path) -> Path:
        if path.suffix.lower() == ".json":
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                return path
            candidate = path.parent / str(data.get("base", "base.png"))
            if candidate.exists():
                return candidate
            return path
        if path.name.lower() != "base.png":
            sibling = path.parent / "base.png"
            if sibling.exists():
                return sibling
        return path

    def clear_workspace(self) -> None:
        if self.render_after_id is not None:
            try:
                self.after_cancel(self.render_after_id)
            except tk.TclError:
                pass
            self.render_after_id = None
        self.base_image = None
        self.base_path = None
        self.active_mask = None
        self.active_mask_path = None
        self.active_light_map = None
        self.active_light_map_path = None
        self.active_shadow_map = None
        self.active_shadow_map_path = None
        self.active_highlight_map = None
        self.active_highlight_map_path = None
        self.layers = []
        self.selected_layer = None
        self.preview_photo = None
        self.preview_bounds = (0, 0, 0, 0)
        self.preview_scale = 1.0
        self.drag_offset = None
        self.transform_mode = None
        self.transform_start_pointer = None
        self.transform_start_layer = None
        self.transform_start_angle = 0.0
        self.resize_anchor_point = None
        self.resize_anchor_local = None
        self.resize_start_vector = None
        self.transform_start_quad = None
        self.transform_start_surface = None
        self.selected_layer_polygon = []
        self.selected_layer_handle_boxes = {}
        self.opacity_value.set(100)
        self.opacity_label.configure(text="100%")
        self.perspective_enabled.set(False)
        self.fit_preview_to_window = True
        self.preview_zoom = 1.0
        self.zoom_text.set(self.t("fit_view"))
        self.cylinder_value.set(0)
        self.cylinder_light_value.set(35)
        self.label_bend_value.set(0)
        self.mesh_fold_value.set(0)
        self.cylinder_label.set("0%")
        self.cylinder_light_label.set("35%")
        self.label_bend_label.set("0%")
        self.mesh_fold_label.set("0%")
        self.base_preview_cache_size = None
        self.base_preview_cache_image = None
        self.layer_preview_cache.clear()
        self.mask_status.set(self.t("no_mask_selected"))
        self.clear_undo_stack()
        self.sync_selected_layer_controls()
        self.refresh_layers()
        self.status.set(self.t("workspace_cleared"))
        self.render_preview()

    def load_mask(self) -> None:
        if self.base_image is None:
            messagebox.showinfo(self.t("app_name"), self.t("load_base_first"))
            return
        self.mask_library_dir = ensure_mask_library_dir()
        path = filedialog.askopenfilename(
            title=self.t("load_mask_from_library"),
            initialdir=str(self.mask_library_dir),
            filetypes=[
                ("Mask package files", "mask.png;*.json"),
                ("PNG", "*.png"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return
        mask_path = self.resolve_mask_path(Path(path))
        try:
            mask = Image.open(mask_path).convert("L")
        except Exception as exc:
            messagebox.showerror(self.t("app_name"), f"{self.t('image_open_failed')}\n{exc}")
            return
        if mask.size != self.base_image.size:
            mask = mask.resize(self.base_image.size, Image.Resampling.LANCZOS)
        if mask.getbbox() is None:
            messagebox.showinfo(self.t("app_name"), self.t("mask_empty"))
            return
        self.push_undo_state()
        self.active_mask = mask
        self.active_mask_path = mask_path
        self.active_light_map = None
        self.active_light_map_path = None
        self.active_shadow_map = None
        self.active_shadow_map_path = None
        self.active_highlight_map = None
        self.active_highlight_map_path = None
        _mask_path, light_map_path, shadow_map_path, highlight_map_path = (
            self.transfer_asset_paths_for_base(mask_path)
        )
        self.load_surface_maps(light_map_path, shadow_map_path, highlight_map_path)
        label = mask_path.parent.name if mask_path.name.lower() == "mask.png" else mask_path.name
        self.mask_status.set(f"{self.t('selected_mask')}: {label}")
        self.status.set(self.t("mask_loaded"))
        self.render_preview()

    def resolve_mask_path(self, path: Path) -> Path:
        if path.suffix.lower() == ".json":
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                return path
            candidate = path.parent / str(data.get("mask", "mask.png"))
            if candidate.exists():
                return candidate
        if path.name.lower() != "mask.png":
            sibling = path.parent / "mask.png"
            if sibling.exists():
                return sibling
        return path

    def add_image_layer(self) -> None:
        if self.base_image is None:
            messagebox.showinfo(self.t("app_name"), self.t("load_base_first"))
            return
        path = filedialog.askopenfilename(
            title=self.t("add_image_layer"),
            filetypes=[("Images", "*.png;*.jpg;*.jpeg;*.webp;*.bmp"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            image = Image.open(path).convert("RGBA")
        except Exception as exc:
            messagebox.showerror(self.t("app_name"), f"{self.t('image_open_failed')}\n{exc}")
            return
        layer = self.create_layer(Path(path), image)
        self.push_undo_state()
        self.layers.append(layer)
        self.selected_layer = len(self.layers) - 1
        self.opacity_value.set(layer.opacity)
        self.sync_selected_layer_controls()
        if layer.mesh_points is not None and layer.fit_to_mask:
            self.status.set(self.t("fabric_layer_added"))
        else:
            self.status.set(self.t("layer_added"))
        self.refresh_layers()
        self.render_preview_now()

    def create_layer(self, path: Path, image: Image.Image) -> ImageLayer:
        assert self.base_image is not None
        if self.active_mask is not None and self.active_mask.getbbox() is not None:
            left, top, right, bottom = self.active_mask.getbbox()
            area_width = max(1, right - left)
            area_height = max(1, bottom - top)
            scale = min(area_width / image.width, area_height / image.height)
            width = max(1, int(image.width * scale))
            height = max(1, int(image.height * scale))
            x = left + (area_width - width) // 2
            y = top + (area_height - height) // 2
            layer = ImageLayer(
                name=path.stem,
                image=image,
                x=x,
                y=y,
                width=width,
                height=height,
                mask=self.active_mask.copy(),
                fit_to_mask=True,
            )
            if self.should_auto_apply_fabric():
                self.apply_fabric_defaults_to_layer(layer)
            return layer
        max_width = max(1, int(self.base_image.width * 0.45))
        max_height = max(1, int(self.base_image.height * 0.45))
        scale = min(max_width / image.width, max_height / image.height, 1.0)
        width = max(1, int(image.width * scale))
        height = max(1, int(image.height * scale))
        x = (self.base_image.width - width) // 2
        y = (self.base_image.height - height) // 2
        return ImageLayer(path.stem, image, x, y, width, height)

    def should_auto_apply_fabric(self) -> bool:
        return (
            self.active_mask is not None
            and self.active_mask.getbbox() is not None
            and (
                self.active_light_map is not None
                or self.active_shadow_map is not None
                or self.active_highlight_map is not None
            )
        )

    def apply_fabric_defaults_to_layer(self, layer: ImageLayer) -> None:
        layer.quad = None
        layer.surface_points = None
        layer.cylinder_amount = 0
        layer.label_bend = 0
        layer.cylinder_light = max(layer.cylinder_light, 68)
        layer.mesh_fold_strength = max(layer.mesh_fold_strength, 65)
        self.ensure_mesh_points(layer, columns=5, rows=5)

    def compose_result(self) -> Optional[Image.Image]:
        if self.base_image is None:
            return None
        result = Image.new("RGBA", self.base_image.size, (0, 0, 0, 0))
        for layer in self.layers:
            if not layer.visible:
                continue
            layer_image = self.build_layer_image(layer)
            if layer.surface_points is not None:
                self.composite_surface_layer(result, layer, layer_image)
                continue
            if layer.mesh_points is not None:
                self.composite_mesh_layer(result, layer, layer_image)
                continue
            if layer.quad is not None:
                self.composite_perspective_layer(result, layer, layer_image)
                continue
            center_x = layer.x + layer.width / 2
            center_y = layer.y + layer.height / 2
            paste_x = int(round(center_x - layer_image.width / 2))
            paste_y = int(round(center_y - layer_image.height / 2))
            if layer.mask is None:
                self.alpha_composite_clipped(
                    result,
                    layer_image,
                    paste_x,
                    paste_y,
                    self.surface_light_strength(layer),
                )
                continue
            masked_layer = Image.new("RGBA", self.base_image.size, (0, 0, 0, 0))
            self.alpha_composite_clipped(masked_layer, layer_image, paste_x, paste_y)
            alpha = ImageChops.multiply(masked_layer.getchannel("A"), layer.mask)
            masked_layer.putalpha(alpha)
            strength = self.surface_light_strength(layer)
            if strength > 0:
                masked_layer = self.apply_surface_lighting(masked_layer, result, strength)
            result.alpha_composite(masked_layer, (0, 0))
        return result

    def compose_preview_result(
        self, display_size: tuple[int, int], draft: bool = False, fast_draft: bool = False
    ) -> Optional[Image.Image]:
        _t0 = time.perf_counter() if _ML_DEBUG else 0.0
        if self.base_image is None:
            return None
        scale_x = display_size[0] / max(1, self.base_image.width)
        scale_y = display_size[1] / max(1, self.base_image.height)
        result = Image.new("RGBA", display_size, (0, 0, 0, 0))
        layers_count = 0
        mesh_layers = 0
        surface_layers = 0
        quad_layers = 0
        for layer in self.layers:
            if not layer.visible:
                continue
            layers_count += 1
            if self.can_use_cached_base_preview(layer, display_size):
                assert self.base_preview_cache_image is not None
                result.alpha_composite(self.base_preview_cache_image, (0, 0))
                continue
            preview_layer = self.scaled_layer_for_preview(layer, scale_x, scale_y, display_size)
            layer_image = self.cached_preview_layer_image(
                preview_layer,
                resample=Image.Resampling.BILINEAR if draft else Image.Resampling.LANCZOS,
                rotate_resample=Image.Resampling.BILINEAR if draft else Image.Resampling.BICUBIC,
                draft=draft,
                fast_draft=fast_draft,
            )
            if preview_layer.surface_points is not None:
                surface_layers += 1
                self.composite_surface_layer(
                    result, preview_layer, layer_image, draft=draft, fast_draft=fast_draft
                )
                continue
            if preview_layer.mesh_points is not None:
                mesh_layers += 1
                self.composite_mesh_layer(
                    result, preview_layer, layer_image, draft=draft, fast_draft=fast_draft
                )
                continue
            if preview_layer.quad is not None:
                quad_layers += 1
                self.composite_perspective_layer(
                    result,
                    preview_layer,
                    layer_image,
                    resample=Image.Resampling.BILINEAR,
                    mask_scale=1,
                )
                continue
            center_x = preview_layer.x + preview_layer.width / 2
            center_y = preview_layer.y + preview_layer.height / 2
            paste_x = int(round(center_x - layer_image.width / 2))
            paste_y = int(round(center_y - layer_image.height / 2))
            if preview_layer.mask is None:
                self.alpha_composite_clipped(
                    result,
                    layer_image,
                    paste_x,
                    paste_y,
                    self.surface_light_strength(preview_layer),
                )
                continue
            masked_layer = Image.new("RGBA", display_size, (0, 0, 0, 0))
            self.alpha_composite_clipped(masked_layer, layer_image, paste_x, paste_y)
            alpha = ImageChops.multiply(masked_layer.getchannel("A"), preview_layer.mask)
            masked_layer.putalpha(alpha)
            strength = self.surface_light_strength(preview_layer)
            if strength > 0:
                masked_layer = self.apply_surface_lighting(
                    masked_layer,
                    result,
                    min(strength, 55) if draft else strength,
                    draft=draft,
                )
            result.alpha_composite(masked_layer, (0, 0))
        if _ML_DEBUG:
            _ml_dbg(
                "compose_preview_result",
                {
                    "dt_ms": int((time.perf_counter() - _t0) * 1000),
                    "draft": draft,
                    "fast_draft": fast_draft,
                    "layers_visible": layers_count,
                    "mesh_layers": mesh_layers,
                    "surface_layers": surface_layers,
                    "quad_layers": quad_layers,
                    "display_w": display_size[0],
                    "display_h": display_size[1],
                },
            )
        return result

    def can_use_cached_base_preview(
        self, layer: ImageLayer, display_size: tuple[int, int]
    ) -> bool:
        if self.base_image is None:
            return False
        if not (
            layer.is_base
            and layer.x == 0
            and layer.y == 0
            and layer.width == self.base_image.width
            and layer.height == self.base_image.height
            and layer.opacity == 100
            and layer.mask is None
            and layer.quad is None
            and layer.surface_points is None
            and layer.mesh_points is None
            and abs(layer.rotation) <= 0.01
            and layer.cylinder_amount <= 0
            and layer.label_bend == 0
        ):
            return False
        if self.base_preview_cache_size != display_size or self.base_preview_cache_image is None:
            self.base_preview_cache_size = display_size
            self.base_preview_cache_image = layer.image.resize(
                display_size, Image.Resampling.BILINEAR
            )
        return True

    def scaled_layer_for_preview(
        self,
        layer: ImageLayer,
        scale_x: float,
        scale_y: float,
        display_size: tuple[int, int],
    ) -> ImageLayer:
        mask = None
        if layer.mask is not None:
            mask = layer.mask.resize(display_size, Image.Resampling.BILINEAR)
        return ImageLayer(
            name=layer.name,
            image=layer.image,
            x=int(round(layer.x * scale_x)),
            y=int(round(layer.y * scale_y)),
            width=max(1, int(round(layer.width * scale_x))),
            height=max(1, int(round(layer.height * scale_y))),
            opacity=layer.opacity,
            visible=layer.visible,
            mask=mask,
            fit_to_mask=layer.fit_to_mask,
            locked=layer.locked,
            is_base=layer.is_base,
            rotation=layer.rotation,
            quad=[(x * scale_x, y * scale_y) for x, y in layer.quad]
            if layer.quad is not None
            else None,
            cylinder_amount=layer.cylinder_amount,
            cylinder_light=layer.cylinder_light,
            label_bend=layer.label_bend,
            surface_points=[(x * scale_x, y * scale_y) for x, y in layer.surface_points]
            if layer.surface_points is not None
            else None,
            mesh_points=[(x * scale_x, y * scale_y) for x, y in layer.mesh_points]
            if layer.mesh_points is not None
            else None,
            mesh_columns=layer.mesh_columns,
            mesh_rows=layer.mesh_rows,
            mesh_fold_strength=layer.mesh_fold_strength,
        )

    def cached_preview_layer_image(
        self,
        layer: ImageLayer,
        resample: Image.Resampling,
        rotate_resample: Image.Resampling,
        draft: bool,
        fast_draft: bool = False,
    ) -> Image.Image:
        _t0 = time.perf_counter() if _ML_DEBUG else 0.0
        key = (
            id(layer.image),
            layer.width,
            layer.height,
            layer.opacity,
            round(layer.rotation, 2),
            layer.cylinder_amount,
            layer.cylinder_light,
            layer.label_bend,
            layer.quad is not None,
            layer.mesh_points is not None,
            layer.mesh_fold_strength,
            draft,
            fast_draft,
        )
        cached = self.layer_preview_cache.get(key)
        if cached is not None:
            if _ML_DEBUG:
                _ml_dbg(
                    "cached_preview_layer_image.hit",
                    {"dt_ms": int((time.perf_counter() - _t0) * 1000)},
                )
            return cached.copy()
        image = self.build_layer_image(
            layer,
            resample=resample,
            rotate_resample=rotate_resample,
            draft=draft,
            fast_draft=fast_draft,
        )
        if len(self.layer_preview_cache) > 18:
            self.layer_preview_cache.clear()
        self.layer_preview_cache[key] = image.copy()
        if _ML_DEBUG:
            _ml_dbg(
                "cached_preview_layer_image.miss",
                {
                    "dt_ms": int((time.perf_counter() - _t0) * 1000),
                    "w": layer.width,
                    "h": layer.height,
                    "draft": draft,
                    "fast_draft": fast_draft,
                    "has_quad": layer.quad is not None,
                    "has_mesh": layer.mesh_points is not None,
                    "opacity": layer.opacity,
                },
            )
        return image

    def build_layer_image(
        self,
        layer: ImageLayer,
        resample: Image.Resampling = Image.Resampling.LANCZOS,
        rotate_resample: Image.Resampling = Image.Resampling.BICUBIC,
        draft: bool = False,
        fast_draft: bool = False,
    ) -> Image.Image:
        _t0 = time.perf_counter() if _ML_DEBUG else 0.0
        layer_image = layer.image.resize((layer.width, layer.height), resample)
        original_size = layer_image.size
        draft_scale = self.live_layer_draft_scale(layer_image.size, fast=fast_draft) if draft else 1.0
        if draft_scale < 0.999:
            layer_image = layer_image.resize(
                (
                    max(1, int(round(layer_image.width * draft_scale))),
                    max(1, int(round(layer_image.height * draft_scale))),
                ),
                Image.Resampling.BILINEAR,
            )
        alpha = layer_image.getchannel("A")
        if layer.opacity < 100:
            alpha = alpha.point(lambda value, opacity=layer.opacity: int(value * opacity / 100))
        layer_image.putalpha(alpha)
        if layer.label_bend != 0:
            layer_image = self.apply_label_bend_warp(layer_image, layer.label_bend)
        if layer.cylinder_amount > 0:
            layer_image = self.apply_cylinder_warp(
                layer_image, layer.cylinder_amount, layer.cylinder_light
            )
        if draft_scale < 0.999:
            layer_image = layer_image.resize(original_size, Image.Resampling.BILINEAR)
        if layer.quad is None and abs(layer.rotation) > 0.01:
            layer_image = layer_image.rotate(
                layer.rotation,
                expand=True,
                resample=rotate_resample,
            )
        if _ML_DEBUG:
            _ml_dbg(
                "build_layer_image",
                {
                    "dt_ms": int((time.perf_counter() - _t0) * 1000),
                    "w": original_size[0],
                    "h": original_size[1],
                    "draft": draft,
                    "fast_draft": fast_draft,
                    "resample": str(resample),
                    "rotate": abs(layer.rotation) > 0.01,
                    "cylinder": layer.cylinder_amount,
                    "label_bend": layer.label_bend,
                },
            )
        return layer_image

    def live_layer_draft_scale(self, size: tuple[int, int], fast: bool = False) -> float:
        width, height = size
        pixels = max(1, width * height)
        max_pixels = 180_000 if fast else 260_000
        max_side = 560 if fast else 720
        scale = min(1.0, math.sqrt(max_pixels / pixels), max_side / max(width, height, 1))
        return max(0.18, min(1.0, scale))

    def live_preview_draft_scale(
        self, size: tuple[int, int], complexity: int = 0, fast: bool = False
    ) -> float:
        width, height = size
        pixels = max(1, width * height)
        max_pixels = 340_000 if fast else 580_000
        max_side = 820 if fast else 1100
        if complexity >= 8:
            max_pixels = int(max_pixels * 0.75)
            max_side = int(max_side * 0.86)
        elif complexity >= 5:
            max_pixels = int(max_pixels * 0.88)
            max_side = int(max_side * 0.93)
        scale = min(1.0, math.sqrt(max_pixels / pixels), max_side / max(width, height, 1))
        return max(0.45, min(1.0, scale))

    def current_preview_complexity(self) -> int:
        score = 0
        for layer in self.layers:
            if not layer.visible:
                continue
            score += 1
            if layer.mesh_points is not None:
                score += 4
                continue
            if layer.surface_points is not None:
                score += 3
                continue
            if layer.quad is not None:
                score += 2
            if layer.cylinder_amount > 0 or layer.label_bend != 0:
                score += 1
            if layer.mask is not None:
                score += 1
        return score

    def apply_label_bend_warp(self, image: Image.Image, bend_percent: int) -> Image.Image:
        bend = max(-100, min(100, int(bend_percent)))
        if bend == 0 or image.width < 4 or image.height < 4:
            return image
        width, height = image.size
        peak = max(1, int(round(height * 0.22 * abs(bend) / 100)))
        expanded = Image.new("RGBA", (width, height + peak * 2), (0, 0, 0, 0))
        source = image.convert("RGBA")
        direction = 1 if bend > 0 else -1
        center = max(1, width - 1)
        for x in range(width):
            normalized = (x / center) * 2 - 1
            curve = 1 - normalized * normalized
            offset = int(round(peak + direction * peak * curve))
            column = source.crop((x, 0, x + 1, height))
            expanded.paste(column, (x, offset), column)
        return expanded.resize((width, height), Image.Resampling.BICUBIC)

    def apply_cylinder_warp(
        self, image: Image.Image, amount_percent: int, light_percent: int
    ) -> Image.Image:
        amount = max(0.0, min(1.0, amount_percent / 100))
        if amount <= 0.01 or image.width < 4:
            return image
        width, height = image.size
        warped = Image.new("RGBA", image.size, (0, 0, 0, 0))
        source = image.convert("RGBA")
        max_margin = max(0, int(round(height * 0.075 * amount)))
        for x in range(width):
            screen = ((x + 0.5) / width) * 2 - 1
            screen = max(-0.999, min(0.999, screen))
            cylinder_x = (math.asin(screen) / math.pi + 0.5) * width
            source_x = (1 - amount) * (x + 0.5) + amount * cylinder_x
            source_x = max(0, min(width - 1, int(round(source_x))))
            edge = abs(screen)
            margin = min(height // 3, int(round(max_margin * (edge**2))))
            column_height = max(1, height - 2 * margin)
            column = source.crop((source_x, 0, source_x + 1, height))
            if column_height != height:
                column = column.resize((1, column_height), Image.Resampling.BILINEAR)
            warped.paste(column, (x, margin), column)

        lighting = max(0.0, min(1.0, light_percent / 100))
        fade = Image.new("L", (width, height), 255)
        fade_draw = ImageDraw.Draw(fade)
        for x in range(width):
            screen = ((x + 0.5) / width) * 2 - 1
            edge = abs(screen)
            value = int(255 * (1 - 0.18 * amount * (edge**2.4)))
            fade_draw.line((x, 0, x, height), fill=max(90, min(255, value)))
        alpha = ImageChops.multiply(warped.getchannel("A"), fade)
        warped.putalpha(alpha)
        if lighting <= 0.01:
            return warped
        shade = Image.new("L", (width, height), 255)
        draw = ImageDraw.Draw(shade)
        highlight = Image.new("L", (width, height), 0)
        highlight_draw = ImageDraw.Draw(highlight)
        for x in range(width):
            screen = ((x + 0.5) / width) * 2 - 1
            side_dark = abs(screen) ** 1.65
            value = int(255 * (1 - 0.48 * amount * lighting * side_dark))
            draw.line((x, 0, x, height), fill=max(45, min(255, value)))
            left_gloss = math.exp(-((screen + 0.34) / 0.16) ** 2)
            center_gloss = math.exp(-((screen - 0.10) / 0.26) ** 2)
            gloss = int(255 * amount * lighting * (0.10 * left_gloss + 0.045 * center_gloss))
            if gloss > 0:
                highlight_draw.line((x, 0, x, height), fill=min(42, gloss))
        red, green, blue, alpha = warped.split()
        red = ImageChops.multiply(red, shade)
        green = ImageChops.multiply(green, shade)
        blue = ImageChops.multiply(blue, shade)
        warped = Image.merge("RGBA", (red, green, blue, alpha))
        highlight = ImageChops.multiply(highlight, alpha)
        if highlight.getbbox() is not None:
            gloss_layer = Image.new("RGBA", (width, height), (255, 255, 255, 0))
            gloss_layer.putalpha(highlight)
            warped.alpha_composite(gloss_layer)
        return warped

    def surface_light_strength(self, layer: ImageLayer) -> int:
        if layer.is_base:
            return 0
        if layer.surface_points is not None or layer.mesh_points is not None:
            return max(0, min(90, layer.cylinder_light))
        if layer.cylinder_amount <= 0:
            return 0
        return max(20, min(90, layer.cylinder_light + int(layer.cylinder_amount * 0.25)))

    def apply_surface_lighting(
        self,
        overlay: Image.Image,
        surface: Image.Image,
        strength_percent: int,
        fold_strength_percent: Optional[int] = None,
        draft: bool = False,
    ) -> Image.Image:
        strength = max(0.0, min(1.0, strength_percent / 100))
        if strength <= 0.01:
            return overlay
        layer = overlay.convert("RGBA")
        alpha = layer.getchannel("A")
        if alpha.getbbox() is None:
            return layer
        if self.active_light_map is not None:
            luminance = self.active_light_map.resize(layer.size, Image.Resampling.BILINEAR)
        else:
            luminance = surface.convert("L").resize(layer.size, Image.Resampling.BILINEAR)
            blur_radius = max(1.0, min(layer.size) / 90)
            luminance = luminance.filter(ImageFilter.GaussianBlur(radius=blur_radius))
        using_fold_maps = fold_strength_percent is not None and (
            self.active_shadow_map is not None or self.active_highlight_map is not None
        )
        if self.active_shadow_map is not None:
            shadow_map = self.active_shadow_map.resize(layer.size, Image.Resampling.BILINEAR)
        else:
            shadow_map = luminance.point(
                lambda value: int(max(0, min(255, (128 - value) * 2))) if value < 128 else 0
            )
        if self.active_highlight_map is not None:
            highlight_map = self.active_highlight_map.resize(layer.size, Image.Resampling.BILINEAR)
        else:
            highlight_map = luminance.point(
                lambda value: int(max(0, min(255, (value - 170) * 3))) if value > 170 else 0
            )
        if using_fold_maps:
            shadow_map = self.local_fold_detail_map(shadow_map)
            highlight_map = self.local_fold_detail_map(highlight_map)
        map_blur = max(0.4, min(layer.size) / 320)
        shadow_map = shadow_map.filter(ImageFilter.GaussianBlur(radius=map_blur))
        highlight_map = highlight_map.filter(ImageFilter.GaussianBlur(radius=map_blur))
        edge_guard = self.surface_effect_guard(alpha)
        shadow_map = ImageChops.multiply(shadow_map, edge_guard)
        highlight_map = ImageChops.multiply(highlight_map, edge_guard)
        fold_strength = strength
        if using_fold_maps:
            fold_strength = strength * max(0.0, min(3.0, fold_strength_percent / 42))
        base_shade = luminance.point(
            lambda value, level=strength: int(255 * (1 - 0.08 * level * (1 - value / 255)))
        )
        shadow_shade = shadow_map.point(
            lambda value, level=fold_strength: max(0, 255 - int(value * 1.35 * level))
        )
        shade = ImageChops.multiply(base_shade, shadow_shade)
        red, green, blue, alpha = layer.split()
        red = ImageChops.multiply(red, shade)
        green = ImageChops.multiply(green, shade)
        blue = ImageChops.multiply(blue, shade)
        shaded = Image.merge("RGBA", (red, green, blue, alpha))
        highlight = highlight_map.point(
            lambda value, level=fold_strength: int(value * 0.30 * level)
        )
        highlight = ImageChops.multiply(highlight, alpha)
        if highlight.getbbox() is not None:
            gloss = Image.new("RGBA", layer.size, (255, 255, 255, 0))
            gloss.putalpha(highlight)
            shaded.alpha_composite(gloss)
        return shaded

    def local_fold_detail_map(self, image: Image.Image) -> Image.Image:
        radius = max(5.0, min(image.size) / 28)
        broad_light = image.filter(ImageFilter.GaussianBlur(radius=radius))
        detail = ImageChops.subtract(image, broad_light, scale=0.55, offset=0)
        return detail.filter(ImageFilter.GaussianBlur(radius=0.55))

    def surface_effect_guard(self, alpha: Image.Image) -> Image.Image:
        bbox = alpha.getbbox()
        if bbox is None:
            return alpha
        shortest = max(1, min(bbox[2] - bbox[0], bbox[3] - bbox[1]))
        filter_size = max(17, min(85, int(round(shortest / 8))))
        if filter_size % 2 == 0:
            filter_size += 1
        shape = alpha.point(lambda value: 255 if value > 12 else 0)
        guard = shape.filter(ImageFilter.MinFilter(filter_size))
        return guard.filter(ImageFilter.GaussianBlur(radius=max(1.2, filter_size * 0.20)))

    def estimate_edge_background_color(self, image: Image.Image) -> tuple[int, int, int]:
        rgba = image.convert("RGBA")
        width, height = rgba.size
        pixels = rgba.load()
        step = max(1, min(width, height) // 90)
        samples: list[tuple[int, int, int]] = []
        for x in range(0, width, step):
            for y in (0, height - 1):
                r, g, b, a = pixels[x, y]
                if a > 20:
                    samples.append((r, g, b))
        for y in range(0, height, step):
            for x in (0, width - 1):
                r, g, b, a = pixels[x, y]
                if a > 20:
                    samples.append((r, g, b))
        if not samples:
            return (255, 255, 255)

        def median_channel(index: int) -> int:
            values = sorted(color[index] for color in samples)
            return values[len(values) // 2]

        return (median_channel(0), median_channel(1), median_channel(2))

    def build_object_clip_mask(self) -> Optional[Image.Image]:
        if self.base_image is None:
            return None
        base = self.base_image.convert("RGBA")
        width, height = base.size
        if width <= 1 or height <= 1:
            return None

        max_side = 1100
        scale = min(1.0, max_side / max(width, height))
        if scale < 1.0:
            work_size = (max(1, int(width * scale)), max(1, int(height * scale)))
            work = base.resize(work_size, Image.Resampling.BILINEAR)
        else:
            work = base
        work_width, work_height = work.size
        bg_r, bg_g, bg_b = self.estimate_edge_background_color(work)
        pixels = work.load()

        def is_background_like(x: int, y: int) -> bool:
            r, g, b, a = pixels[x, y]
            if a < 20:
                return True
            diff = math.sqrt((r - bg_r) ** 2 + (g - bg_g) ** 2 + (b - bg_b) ** 2)
            saturation = max(r, g, b) - min(r, g, b)
            bright_neutral = max(r, g, b) >= 226 and saturation <= 34
            return diff <= 58 or bright_neutral

        visited = bytearray(work_width * work_height)
        queue: deque[tuple[int, int]] = deque()

        def add_seed(x: int, y: int) -> None:
            index = y * work_width + x
            if visited[index] or not is_background_like(x, y):
                return
            visited[index] = 1
            queue.append((x, y))

        for x in range(work_width):
            add_seed(x, 0)
            add_seed(x, work_height - 1)
        for y in range(work_height):
            add_seed(0, y)
            add_seed(work_width - 1, y)

        while queue:
            x, y = queue.popleft()
            for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if nx < 0 or ny < 0 or nx >= work_width or ny >= work_height:
                    continue
                index = ny * work_width + nx
                if visited[index] or not is_background_like(nx, ny):
                    continue
                visited[index] = 1
                queue.append((nx, ny))

        values = bytearray(work_width * work_height)
        for index, is_background in enumerate(visited):
            values[index] = 0 if is_background else 255
        mask = Image.frombytes("L", (work_width, work_height), bytes(values))
        mask = mask.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(radius=1.25))
        if mask.size != (width, height):
            mask = mask.resize((width, height), Image.Resampling.BILINEAR)
        return mask

    def composite_perspective_layer(
        self,
        result: Image.Image,
        layer: ImageLayer,
        layer_image: Image.Image,
        resample: Image.Resampling = Image.Resampling.BICUBIC,
        mask_scale: int = 3,
    ) -> None:
        if layer.quad is None:
            return
        xs = [point[0] for point in layer.quad]
        ys = [point[1] for point in layer.quad]
        left = math.floor(min(xs))
        top = math.floor(min(ys))
        right = math.ceil(max(xs))
        bottom = math.ceil(max(ys))
        width = max(1, right - left)
        height = max(1, bottom - top)
        if width <= 1 or height <= 1:
            return
        destination = [(x - left, y - top) for x, y in layer.quad]
        source = [
            (0.0, 0.0),
            (float(layer_image.width), 0.0),
            (float(layer_image.width), float(layer_image.height)),
            (0.0, float(layer_image.height)),
        ]
        try:
            coefficients = self.perspective_coefficients(destination, source)
        except ValueError:
            return
        warped = layer_image.transform(
            (width, height),
            Image.Transform.PERSPECTIVE,
            coefficients,
            resample,
        )
        polygon_alpha = self.polygon_alpha_mask((width, height), destination, scale=mask_scale)
        alpha = ImageChops.multiply(warped.getchannel("A"), polygon_alpha)
        if layer.mask is not None and self.base_image is not None:
            mask_crop = layer.mask.crop((left, top, right, bottom))
            if mask_crop.size != (width, height):
                mask_crop = mask_crop.resize((width, height), Image.Resampling.LANCZOS)
            alpha = ImageChops.multiply(alpha, mask_crop)
        warped.putalpha(alpha)
        self.alpha_composite_clipped(
            result,
            warped,
            left,
            top,
            self.surface_light_strength(layer),
        )

    def composite_surface_layer(
        self,
        result: Image.Image,
        layer: ImageLayer,
        layer_image: Image.Image,
        draft: bool = False,
        fast_draft: bool = False,
    ) -> None:
        _t0 = time.perf_counter() if _ML_DEBUG else 0.0
        points = self.surface_points_for_layer(layer)
        if points is None:
            return
        source_width, source_height = layer_image.size
        if source_width <= 1 or source_height <= 1:
            return
        segments = max(6, min(source_width, 12 if fast_draft else 18 if draft else 36))
        patch_layer = Image.new("RGBA", result.size, (0, 0, 0, 0))
        resample = Image.Resampling.BILINEAR if draft else Image.Resampling.BICUBIC
        mask_scale = 1 if draft else 2

        for index in range(segments):
            u0 = index / segments
            u1 = (index + 1) / segments
            source_left = int(round(u0 * source_width))
            source_right = int(round(u1 * source_width))
            if source_right <= source_left:
                continue
            strip = layer_image.crop((source_left, 0, source_right, source_height))
            top_left = self.surface_uv_point(points, u0, 0.0)
            top_right = self.surface_uv_point(points, u1, 0.0)
            bottom_right = self.surface_uv_point(points, u1, 1.0)
            bottom_left = self.surface_uv_point(points, u0, 1.0)
            destination = [top_left, top_right, bottom_right, bottom_left]
            xs = [point[0] for point in destination]
            ys = [point[1] for point in destination]
            left = math.floor(min(xs))
            top = math.floor(min(ys))
            right = math.ceil(max(xs))
            bottom = math.ceil(max(ys))
            width = max(1, right - left)
            height = max(1, bottom - top)
            if width <= 1 or height <= 1:
                continue
            local_destination = [(x - left, y - top) for x, y in destination]
            source = [
                (0.0, 0.0),
                (float(strip.width), 0.0),
                (float(strip.width), float(strip.height)),
                (0.0, float(strip.height)),
            ]
            try:
                coefficients = self.perspective_coefficients(local_destination, source)
            except ValueError:
                continue
            warped = strip.transform(
                (width, height),
                Image.Transform.PERSPECTIVE,
                coefficients,
                resample,
            )
            alpha = ImageChops.multiply(
                warped.getchannel("A"),
                self.polygon_alpha_mask((width, height), local_destination, scale=mask_scale),
            )
            if layer.mask is not None:
                mask_crop = layer.mask.crop((left, top, right, bottom))
                if mask_crop.size != (width, height):
                    mask_crop = mask_crop.resize((width, height), Image.Resampling.BILINEAR)
                alpha = ImageChops.multiply(alpha, mask_crop)
            warped.putalpha(alpha)
            self.alpha_composite_clipped(patch_layer, warped, left, top)

        strength = self.surface_light_strength(layer)
        if strength > 0:
            patch_layer = self.apply_surface_lighting(
                patch_layer,
                result,
                min(strength, 55) if draft else strength,
                layer.mesh_fold_strength if layer.mesh_points is not None else None,
                draft=draft,
            )
        result.alpha_composite(patch_layer, (0, 0))
        if _ML_DEBUG:
            _ml_dbg(
                "composite_surface_layer",
                {
                    "dt_ms": int((time.perf_counter() - _t0) * 1000),
                    "segments": segments,
                    "draft": draft,
                    "fast_draft": fast_draft,
                    "src_w": source_width,
                    "src_h": source_height,
                },
            )

    def apply_mesh_fold_lighting(
        self,
        image: Image.Image,
        layer: ImageLayer,
        points: list[tuple[float, float]],
        strength_percent: int,
    ) -> Image.Image:
        strength = max(0.0, min(1.0, strength_percent / 100))
        if strength <= 0.01:
            return image
        alpha = image.getchannel("A")
        if alpha.getbbox() is None:
            return image
        width, height = image.size
        columns = layer.mesh_columns
        rows = layer.mesh_rows
        shadow = Image.new("L", image.size, 0)
        highlight = Image.new("L", image.size, 0)
        shadow_draw = ImageDraw.Draw(shadow)
        highlight_draw = ImageDraw.Draw(highlight)
        line_width = max(6, int(round(min(width, height) / 72)))
        offset = max(2, int(round(line_width * 1.12)))

        def draw_fold_line(polyline: list[tuple[float, float]], base_opacity: int) -> None:
            if len(polyline) < 2:
                return
            start_x, start_y = polyline[0]
            end_x, end_y = polyline[-1]
            dx = end_x - start_x
            dy = end_y - start_y
            length = math.hypot(dx, dy)
            if length < 1:
                return
            normal_x = -dy / length
            normal_y = dx / length
            bend = self.polyline_bend_score(polyline)
            bend_factor = min(1.0, bend * 11.5)
            if bend_factor < 0.04:
                return
            opacity = min(235, int(base_opacity * strength * (0.35 + bend_factor * 0.95)))
            if opacity <= 0:
                return
            shadow_line = [
                (x + normal_x * offset, y + normal_y * offset) for x, y in polyline
            ]
            highlight_line = [
                (x - normal_x * offset, y - normal_y * offset) for x, y in polyline
            ]
            shadow_draw.line(shadow_line, fill=opacity, width=line_width, joint="curve")
            highlight_draw.line(
                highlight_line,
                fill=max(0, int(opacity * 0.08)),
                width=max(2, int(round(line_width * 0.62))),
                joint="curve",
            )

        fold_samples = max(12, (max(columns, rows) - 1) * 8)
        for column in range(1, columns - 1):
            u = column / (columns - 1)
            draw_fold_line(
                [
                    self.mesh_uv_point(points, columns, rows, u, index / fold_samples)
                    for index in range(fold_samples + 1)
                ],
                165,
            )
        for row in range(1, rows - 1):
            v = row / (rows - 1)
            draw_fold_line(
                [
                    self.mesh_uv_point(points, columns, rows, index / fold_samples, v)
                    for index in range(fold_samples + 1)
                ],
                55,
            )

        self.draw_procedural_fabric_folds(
            shadow_draw,
            highlight_draw,
            alpha.getbbox(),
            strength,
            line_width,
        )

        blur_radius = max(3.0, line_width * 2.15)
        shadow = shadow.filter(ImageFilter.GaussianBlur(radius=blur_radius))
        highlight = highlight.filter(ImageFilter.GaussianBlur(radius=blur_radius * 0.9))
        edge_guard = self.surface_effect_guard(alpha)
        shadow = ImageChops.multiply(shadow, edge_guard)
        highlight = ImageChops.multiply(highlight, edge_guard)
        shade = shadow.point(lambda value: max(0, 255 - int(value * 1.28)))
        red, green, blue, alpha_channel = image.split()
        red = ImageChops.multiply(red, shade)
        green = ImageChops.multiply(green, shade)
        blue = ImageChops.multiply(blue, shade)
        shaded = Image.merge("RGBA", (red, green, blue, alpha_channel))
        if highlight.getbbox() is not None:
            gloss = Image.new("RGBA", image.size, (255, 255, 255, 0))
            gloss.putalpha(highlight.point(lambda value: int(value * 0.10)))
            shaded.alpha_composite(gloss)
        return shaded

    def draw_procedural_fabric_folds(
        self,
        shadow_draw: ImageDraw.ImageDraw,
        highlight_draw: ImageDraw.ImageDraw,
        bbox: Optional[tuple[int, int, int, int]],
        strength: float,
        base_width: int,
    ) -> None:
        if bbox is None or strength <= 0.01:
            return
        left, top, right, bottom = bbox
        span_width = max(1, right - left)
        span_height = max(1, bottom - top)
        if span_width < 24 or span_height < 24:
            return
        fold_count = max(3, min(12, int(round(span_width / 95))))
        amplitude = max(3.0, min(24.0, span_width * 0.035))
        vertical_step = max(4, int(round(span_height / 90)))
        fold_width = max(3, int(round(base_width * 0.78)))
        for index in range(fold_count):
            position = (index + 0.55) / fold_count
            center_x = left + span_width * position
            phase = index * 1.41
            points: list[tuple[float, float]] = []
            for y in range(top, bottom + 1, vertical_step):
                v = (y - top) / span_height
                envelope = 0.35 + 0.65 * math.sin(math.pi * v) ** 2
                wave = math.sin(v * math.pi * (2.2 + 0.18 * (index % 3)) + phase)
                x = center_x + wave * amplitude * envelope
                points.append((x, y))
            if len(points) < 2:
                continue
            side = -1 if index % 2 else 1
            opacity = min(115, int((54 + (index % 3) * 10) * strength))
            if opacity <= 0:
                continue
            shadow_line = [(x + side * fold_width * 0.65, y) for x, y in points]
            highlight_line = [(x - side * fold_width * 0.70, y) for x, y in points]
            shadow_draw.line(shadow_line, fill=opacity, width=fold_width, joint="curve")
            highlight_draw.line(
                highlight_line,
                fill=max(0, int(opacity * 0.30)),
                width=max(2, int(round(fold_width * 0.55))),
                joint="curve",
            )

    def polyline_bend_score(self, polyline: list[tuple[float, float]]) -> float:
        if len(polyline) <= 2:
            return 0.0
        start_x, start_y = polyline[0]
        end_x, end_y = polyline[-1]
        dx = end_x - start_x
        dy = end_y - start_y
        length = math.hypot(dx, dy)
        if length < 1:
            return 0.0
        max_distance = 0.0
        for x, y in polyline[1:-1]:
            distance = abs(dy * x - dx * y + end_x * start_y - end_y * start_x) / length
            max_distance = max(max_distance, distance)
        return max_distance / max(1.0, length)

    def composite_mesh_layer(
        self,
        result: Image.Image,
        layer: ImageLayer,
        layer_image: Image.Image,
        draft: bool = False,
        fast_draft: bool = False,
    ) -> None:
        _t0 = time.perf_counter() if _ML_DEBUG else 0.0
        points = self.mesh_points_for_layer(layer)
        if points is None:
            return
        columns = layer.mesh_columns
        rows = layer.mesh_rows
        source_width, source_height = layer_image.size
        if columns < 2 or rows < 2 or source_width <= 1 or source_height <= 1:
            return
        patch_layer = Image.new("RGBA", result.size, (0, 0, 0, 0))
        resample = Image.Resampling.BILINEAR if draft else Image.Resampling.BICUBIC
        mask_scale = 1 if draft else 2

        subdivisions = 1 if fast_draft else 2 if draft else 10
        render_columns = max(1, (columns - 1) * subdivisions)
        render_rows = max(1, (rows - 1) * subdivisions)

        for row in range(render_rows):
            v0 = row / render_rows
            v1 = (row + 1) / render_rows
            source_top = int(round(v0 * source_height))
            source_bottom = int(round(v1 * source_height))
            if source_bottom <= source_top:
                continue
            for column in range(render_columns):
                u0 = column / render_columns
                u1 = (column + 1) / render_columns
                source_left = int(round(u0 * source_width))
                source_right = int(round(u1 * source_width))
                if source_right <= source_left:
                    continue
                tile = layer_image.crop((source_left, source_top, source_right, source_bottom))
                top_left = self.mesh_uv_point(points, columns, rows, u0, v0)
                top_right = self.mesh_uv_point(points, columns, rows, u1, v0)
                bottom_right = self.mesh_uv_point(points, columns, rows, u1, v1)
                bottom_left = self.mesh_uv_point(points, columns, rows, u0, v1)
                seam_overlap = 0.9 if draft else 1.75
                destination = self.expand_polygon_points(
                    [top_left, top_right, bottom_right, bottom_left],
                    seam_overlap,
                )
                xs = [point[0] for point in destination]
                ys = [point[1] for point in destination]
                left = math.floor(min(xs))
                top = math.floor(min(ys))
                right = math.ceil(max(xs))
                bottom = math.ceil(max(ys))
                width = max(1, right - left)
                height = max(1, bottom - top)
                if width <= 1 or height <= 1:
                    continue
                local_destination = [(x - left, y - top) for x, y in destination]
                source = [
                    (0.0, 0.0),
                    (float(tile.width), 0.0),
                    (float(tile.width), float(tile.height)),
                    (0.0, float(tile.height)),
                ]
                try:
                    coefficients = self.perspective_coefficients(local_destination, source)
                except ValueError:
                    continue
                warped = tile.transform(
                    (width, height),
                    Image.Transform.PERSPECTIVE,
                    coefficients,
                    resample,
                )
                tile_mask = self.polygon_alpha_mask(
                    (width, height), local_destination, scale=mask_scale
                )
                tile_mask = tile_mask.filter(ImageFilter.MaxFilter(3 if draft else 7))
                alpha = ImageChops.multiply(warped.getchannel("A"), tile_mask)
                if layer.mask is not None:
                    mask_crop = layer.mask.crop((left, top, right, bottom))
                    if mask_crop.size != (width, height):
                        mask_crop = mask_crop.resize((width, height), Image.Resampling.BILINEAR)
                    alpha = ImageChops.multiply(alpha, mask_crop)
                warped.putalpha(alpha)
                self.alpha_composite_clipped(patch_layer, warped, left, top)

        outline_mask = self.polygon_alpha_mask(
            result.size,
            self.mesh_outline_polygon(layer),
            scale=1 if draft else 2,
        )
        patch_layer.putalpha(ImageChops.multiply(patch_layer.getchannel("A"), outline_mask))
        patch_layer = self.fill_mesh_micro_gaps(
            patch_layer,
            outline_mask,
            layer.mask,
            draft=draft,
        )
        strength = self.surface_light_strength(layer)
        if strength > 0:
            patch_layer = self.apply_surface_lighting(
                patch_layer,
                result,
                min(strength, 55) if draft else strength,
                layer.mesh_fold_strength if layer.mesh_points is not None else None,
                draft=draft,
            )
        result.alpha_composite(patch_layer, (0, 0))
        if _ML_DEBUG:
            _ml_dbg(
                "composite_mesh_layer",
                {
                    "dt_ms": int((time.perf_counter() - _t0) * 1000),
                    "columns": columns,
                    "rows": rows,
                    "render_cols": render_columns,
                    "render_rows": render_rows,
                    "draft": draft,
                    "fast_draft": fast_draft,
                },
            )

    def fill_mesh_micro_gaps(
        self,
        image: Image.Image,
        outline_mask: Image.Image,
        boundary_mask: Optional[Image.Image] = None,
        draft: bool = False,
    ) -> Image.Image:
        alpha = image.getchannel("A")
        if alpha.getbbox() is None:
            return image
        expanded_alpha = alpha.filter(ImageFilter.MaxFilter(5 if draft else 9))
        expanded_alpha = ImageChops.multiply(expanded_alpha, outline_mask)
        if boundary_mask is not None:
            soft_mask = boundary_mask
            if soft_mask.size != image.size:
                soft_mask = soft_mask.resize(image.size, Image.Resampling.BILINEAR)
            soft_mask = soft_mask.filter(ImageFilter.GaussianBlur(radius=0.7 if draft else 1.2))
            expanded_alpha = ImageChops.multiply(expanded_alpha, soft_mask)
        gap_alpha = ImageChops.subtract(expanded_alpha, alpha)
        if gap_alpha.getbbox() is None:
            return image
        fill = self.blur_straight_rgba(image, 0.55 if draft else 0.9)
        fill.putalpha(expanded_alpha)
        fill.alpha_composite(image)
        return fill

    def blur_straight_rgba(self, image: Image.Image, radius: float) -> Image.Image:
        red, green, blue, alpha = image.split()
        blurred_alpha = alpha.filter(ImageFilter.GaussianBlur(radius=radius))
        safe_alpha = blurred_alpha.point(lambda value: max(1, value))

        def blur_channel(channel: Image.Image) -> Image.Image:
            premultiplied = ImageChops.multiply(channel, alpha).filter(
                ImageFilter.GaussianBlur(radius=radius)
            )
            return ImageMath.unsafe_eval(
                "convert((c * 255) / a, 'L')",
                c=premultiplied,
                a=safe_alpha,
            )

        return Image.merge(
            "RGBA",
            (
                blur_channel(red),
                blur_channel(green),
                blur_channel(blue),
                blurred_alpha,
            ),
        )

    def expand_polygon_points(
        self, points: list[tuple[float, float]], pixels: float
    ) -> list[tuple[float, float]]:
        if pixels <= 0 or len(points) < 3:
            return points
        center_x = sum(x for x, _y in points) / len(points)
        center_y = sum(y for _x, y in points) / len(points)
        expanded: list[tuple[float, float]] = []
        for x, y in points:
            dx = x - center_x
            dy = y - center_y
            length = math.hypot(dx, dy)
            if length <= 0.001:
                expanded.append((x, y))
                continue
            expanded.append((x + dx / length * pixels, y + dy / length * pixels))
        return expanded

    def surface_points_for_layer(
        self, layer: ImageLayer
    ) -> Optional[list[tuple[float, float]]]:
        if layer.surface_points is None or len(layer.surface_points) < 6:
            return None
        return [tuple(point) for point in layer.surface_points[:6]]

    def mesh_points_for_layer(self, layer: ImageLayer) -> Optional[list[tuple[float, float]]]:
        if (
            layer.mesh_points is None
            or layer.mesh_columns < 2
            or layer.mesh_rows < 2
            or len(layer.mesh_points) != layer.mesh_columns * layer.mesh_rows
        ):
            return None
        return [tuple(point) for point in layer.mesh_points]

    def mesh_uv_point(
        self,
        points: list[tuple[float, float]],
        columns: int,
        rows: int,
        u: float,
        v: float,
    ) -> tuple[float, float]:
        u = max(0.0, min(1.0, u))
        v = max(0.0, min(1.0, v))
        grid_x = u * (columns - 1)
        grid_y = v * (rows - 1)
        x_index = min(columns - 2, max(0, int(math.floor(grid_x))))
        y_index = min(rows - 2, max(0, int(math.floor(grid_y))))
        tx = grid_x - x_index
        ty = grid_y - y_index
        row_points: list[tuple[float, float]] = []
        for row_offset in (-1, 0, 1, 2):
            row = max(0, min(rows - 1, y_index + row_offset))
            p0 = points[row * columns + max(0, min(columns - 1, x_index - 1))]
            p1 = points[row * columns + x_index]
            p2 = points[row * columns + x_index + 1]
            p3 = points[row * columns + max(0, min(columns - 1, x_index + 2))]
            row_points.append(self.catmull_rom_point(p0, p1, p2, p3, tx))
        return self.catmull_rom_point(row_points[0], row_points[1], row_points[2], row_points[3], ty)

    def catmull_rom_point(
        self,
        p0: tuple[float, float],
        p1: tuple[float, float],
        p2: tuple[float, float],
        p3: tuple[float, float],
        t: float,
    ) -> tuple[float, float]:
        return (
            self.catmull_rom_value(p0[0], p1[0], p2[0], p3[0], t),
            self.catmull_rom_value(p0[1], p1[1], p2[1], p3[1], t),
        )

    def catmull_rom_value(self, p0: float, p1: float, p2: float, p3: float, t: float) -> float:
        t2 = t * t
        t3 = t2 * t
        return 0.5 * (
            2 * p1
            + (-p0 + p2) * t
            + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2
            + (-p0 + 3 * p1 - 3 * p2 + p3) * t3
        )

    def surface_uv_point(
        self, points: list[tuple[float, float]], u: float, v: float
    ) -> tuple[float, float]:
        a, b, c, d, top_control, bottom_control = points[:6]
        top = self.quadratic_bezier(a, top_control, b, u)
        bottom = self.quadratic_bezier(d, bottom_control, c, u)
        return (
            top[0] + (bottom[0] - top[0]) * v,
            top[1] + (bottom[1] - top[1]) * v,
        )

    def quadratic_bezier(
        self,
        p0: tuple[float, float],
        p1: tuple[float, float],
        p2: tuple[float, float],
        t: float,
    ) -> tuple[float, float]:
        u = 1.0 - t
        return (
            u * u * p0[0] + 2.0 * u * t * p1[0] + t * t * p2[0],
            u * u * p0[1] + 2.0 * u * t * p1[1] + t * t * p2[1],
        )

    def perspective_coefficients(
        self,
        destination: list[tuple[float, float]],
        source: list[tuple[float, float]],
    ) -> tuple[float, ...]:
        matrix: list[list[float]] = []
        values: list[float] = []
        for (x, y), (u, v) in zip(destination, source):
            matrix.append([x, y, 1.0, 0.0, 0.0, 0.0, -u * x, -u * y])
            values.append(u)
            matrix.append([0.0, 0.0, 0.0, x, y, 1.0, -v * x, -v * y])
            values.append(v)
        return tuple(self.solve_linear_system(matrix, values))

    def solve_linear_system(self, matrix: list[list[float]], values: list[float]) -> list[float]:
        size = len(values)
        rows = [matrix[index][:] + [values[index]] for index in range(size)]
        for column in range(size):
            pivot = max(range(column, size), key=lambda row: abs(rows[row][column]))
            if abs(rows[pivot][column]) < 1e-9:
                raise ValueError("Perspective points are too close to a line.")
            rows[column], rows[pivot] = rows[pivot], rows[column]
            pivot_value = rows[column][column]
            rows[column] = [value / pivot_value for value in rows[column]]
            for row in range(size):
                if row == column:
                    continue
                factor = rows[row][column]
                if abs(factor) < 1e-12:
                    continue
                rows[row] = [
                    rows[row][item] - factor * rows[column][item] for item in range(size + 1)
                ]
        return [rows[row][-1] for row in range(size)]

    def polygon_alpha_mask(
        self, size: tuple[int, int], points: list[tuple[float, float]], scale: int = 3
    ) -> Image.Image:
        width, height = size
        scale = max(1, scale)
        mask = Image.new("L", (width * scale, height * scale), 0)
        scaled_points = [(x * scale, y * scale) for x, y in points]
        ImageDraw.Draw(mask).polygon(scaled_points, fill=255)
        return mask.resize(size, Image.Resampling.LANCZOS)

    def alpha_composite_clipped(
        self,
        base: Image.Image,
        overlay: Image.Image,
        x: int,
        y: int,
        surface_light_percent: int = 0,
    ) -> None:
        left = max(0, x)
        top = max(0, y)
        right = min(base.width, x + overlay.width)
        bottom = min(base.height, y + overlay.height)
        if right <= left or bottom <= top:
            return
        crop = overlay.crop((left - x, top - y, right - x, bottom - y))
        if surface_light_percent > 0:
            surface = base.crop((left, top, right, bottom))
            crop = self.apply_surface_lighting(crop, surface, surface_light_percent)
        base.alpha_composite(crop, (left, top))

    def render_preview(self, draft: bool = False, fast_draft: bool = False) -> None:
        _t0 = time.perf_counter() if _ML_DEBUG else 0.0
        self.render_after_id = None
        self.preview_is_draft = draft
        self.update_apply_button()
        x_view = self.canvas.xview()
        y_view = self.canvas.yview()
        self.canvas.delete("all")
        width = max(self.canvas.winfo_width(), 1)
        height = max(self.canvas.winfo_height(), 1)
        if self.base_image is None:
            self.preview_bounds = (0, 0, 0, 0)
            self.canvas.configure(scrollregion=(0, 0, width, height))
            self.canvas.create_text(
                width / 2,
                height / 2,
                text=self.t("mockup_drop_hint"),
                fill="#68707a",
                font=("Segoe UI", 16),
                width=max(width - 120, 240),
            )
            if _ML_DEBUG:
                _ml_dbg(
                    "render_preview.empty",
                    {"dt_ms": int((time.perf_counter() - _t0) * 1000), "canvas_w": width, "canvas_h": height},
                )
            return
        display_size = self.display_size(
            self.base_image, max(1, width - 24), max(1, height - 24)
        )
        render_size = display_size
        preview_scale = 1.0
        complexity = self.current_preview_complexity() if draft else 0
        if draft:
            preview_scale = self.live_preview_draft_scale(
                display_size, complexity=complexity, fast=fast_draft
            )
            if preview_scale < 0.999:
                render_size = (
                    max(1, int(round(display_size[0] * preview_scale))),
                    max(1, int(round(display_size[1] * preview_scale))),
                )
        if self.show_result.get():
            preview = self.compose_preview_result(render_size, draft=draft, fast_draft=fast_draft)
        else:
            preview = self.base_image.resize(
                render_size,
                Image.Resampling.BILINEAR if draft else Image.Resampling.LANCZOS,
            )
        if preview is None:
            return
        if render_size != display_size:
            preview = preview.resize(display_size, Image.Resampling.BILINEAR)
        if (
            self.show_result.get()
            and self.active_mask is not None
            and not any(layer.mask is not None for layer in self.layers)
        ):
            self.add_mask_overlay(preview, display_size)
        self.preview_photo = ImageTk.PhotoImage(preview)
        scroll_width = max(width, display_size[0] + 24)
        scroll_height = max(height, display_size[1] + 24)
        x = max(12, (scroll_width - display_size[0]) // 2 if display_size[0] < width else 12)
        y = max(12, (scroll_height - display_size[1]) // 2 if display_size[1] < height else 12)
        self.preview_bounds = (x, y, display_size[0], display_size[1])
        self.canvas.configure(scrollregion=(0, 0, scroll_width, scroll_height))
        self.canvas.create_image(x, y, anchor=tk.NW, image=self.preview_photo)
        if scroll_width > width or scroll_height > height:
            self.canvas.xview_moveto(x_view[0])
            self.canvas.yview_moveto(y_view[0])
        if self.show_result.get() and not self.preview_is_draft:
            self.draw_selected_outline()
        if _ML_DEBUG:
            _ml_dbg(
                "render_preview",
                {
                    "dt_ms": int((time.perf_counter() - _t0) * 1000),
                    "draft": draft,
                    "fast_draft": fast_draft,
                    "canvas_w": width,
                    "canvas_h": height,
                    "display_w": display_size[0],
                    "display_h": display_size[1],
                    "render_w": render_size[0],
                    "render_h": render_size[1],
                    "draft_scale": round(preview_scale, 3),
                    "complexity": complexity,
                    "layers": len(self.layers),
                    "show_result": bool(self.show_result.get()),
                },
            )

    def request_render_preview(
        self, delay_ms: int = 30, draft: bool = False, fast_draft: bool = False
    ) -> None:
        if self.render_after_id is not None:
            try:
                self.after_cancel(self.render_after_id)
            except tk.TclError:
                pass
        if draft:
            self.preview_is_draft = True
            self.update_apply_button()
        self.render_after_id = self.after(
            delay_ms, lambda: self.render_preview(draft=draft, fast_draft=fast_draft)
        )

    def render_preview_now(self) -> None:
        if self.render_after_id is not None:
            try:
                self.after_cancel(self.render_after_id)
            except tk.TclError:
                pass
            self.render_after_id = None
        self.render_preview()

    def apply_preview(self) -> None:
        self.apply_selected_control_values()
        self.render_preview_now()
        self.status.set(self.t("preview_applied"))

    def update_apply_button(self) -> None:
        if hasattr(self, "apply_button"):
            state = tk.NORMAL if self.preview_is_draft else tk.DISABLED
            self.apply_button.configure(state=state)

    def mark_preview_dirty(
        self, status_key: str = "draft_preview_ready", update_status: bool = True
    ) -> None:
        if not self.preview_is_draft:
            self.preview_is_draft = True
            self.update_apply_button()
        if update_status and hasattr(self, "status"):
            self.status.set(self.t(status_key))

    def apply_selected_control_values(self) -> None:
        if self.active_slider_control == "opacity":
            self.update_selected_opacity()
            return
        if self.active_slider_control in {
            "cylinder",
            "cylinder_light",
            "label_bend",
            "mesh_fold",
        }:
            self.update_selected_cylinder()
            return
        self.update_selected_opacity()
        self.update_selected_cylinder()

    def add_mask_overlay(self, preview: Image.Image, display_size: tuple[int, int]) -> None:
        if self.active_mask is None:
            return
        mask = self.active_mask.resize(display_size, Image.Resampling.NEAREST)
        overlay = Image.new("RGBA", display_size, (13, 110, 253, 0))
        overlay.putalpha(mask.point(lambda value: int(value * 35 / 255)))
        preview.alpha_composite(overlay)

    def draw_selected_outline(self) -> None:
        self.selected_layer_polygon = []
        self.selected_layer_handle_boxes = {}
        if self.selected_layer is None or self.selected_layer >= len(self.layers):
            return
        layer = self.layers[self.selected_layer]
        if layer.locked or not layer.visible:
            return
        if layer.mesh_points is not None:
            self.draw_mesh_outline(layer)
            return
        if layer.surface_points is not None:
            self.draw_surface_outline(layer)
            return
        corner_names = ("nw", "ne", "se", "sw")
        points = [self.image_to_preview_point(px, py) for px, py in self.layer_corners(layer)]
        self.selected_layer_polygon = points
        self.canvas.create_line(
            points + [points[0]],
            fill="#0d6efd",
            width=2,
            joinstyle=tk.ROUND,
            tags=("selection",),
        )
        for name, (px, py) in zip(corner_names, points):
            box = (px - 6, py - 6, px + 6, py + 6)
            self.selected_layer_handle_boxes[name] = box
            self.canvas.create_rectangle(
                *box,
                fill="#ffffff",
                outline="#0d6efd",
                width=2,
                tags=("selection",),
            )

        center = self.image_to_preview_point(layer.x + layer.width / 2, layer.y + layer.height / 2)
        top_mid = (
            int(round((points[0][0] + points[1][0]) / 2)),
            int(round((points[0][1] + points[1][1]) / 2)),
        )
        vx = top_mid[0] - center[0]
        vy = top_mid[1] - center[1]
        length = math.hypot(vx, vy) or 1.0
        rotate_point = (
            int(round(top_mid[0] + vx / length * 34)),
            int(round(top_mid[1] + vy / length * 34)),
        )
        self.canvas.create_line(
            top_mid,
            rotate_point,
            fill="#0d6efd",
            width=2,
            tags=("selection",),
        )
        rotate_box = (
            rotate_point[0] - 7,
            rotate_point[1] - 7,
            rotate_point[0] + 7,
            rotate_point[1] + 7,
        )
        self.selected_layer_handle_boxes["rotate"] = rotate_box
        self.canvas.create_oval(
            *rotate_box,
            fill="#ffffff",
            outline="#0d6efd",
            width=2,
            tags=("selection",),
        )

    def draw_surface_outline(self, layer: ImageLayer) -> None:
        points = self.surface_points_for_layer(layer)
        if points is None:
            return
        top_curve = [
            self.image_to_preview_point(*self.surface_uv_point(points, index / 20, 0.0))
            for index in range(21)
        ]
        bottom_curve = [
            self.image_to_preview_point(*self.surface_uv_point(points, index / 20, 1.0))
            for index in range(21)
        ]
        self.selected_layer_polygon = top_curve + list(reversed(bottom_curve))
        self.canvas.create_line(
            top_curve,
            fill="#0d6efd",
            width=2,
            smooth=True,
            tags=("selection",),
        )
        self.canvas.create_line(
            bottom_curve,
            fill="#0d6efd",
            width=2,
            smooth=True,
            tags=("selection",),
        )
        for u in (0.25, 0.5, 0.75):
            line = [
                self.image_to_preview_point(*self.surface_uv_point(points, u, v / 8))
                for v in range(9)
            ]
            self.canvas.create_line(
                line,
                fill="#66a6ff",
                width=1,
                dash=(3, 3),
                tags=("selection",),
            )
        for v in (0.33, 0.66):
            line = [
                self.image_to_preview_point(*self.surface_uv_point(points, u / 16, v))
                for u in range(17)
            ]
            self.canvas.create_line(
                line,
                fill="#66a6ff",
                width=1,
                dash=(3, 3),
                smooth=True,
                tags=("selection",),
            )
        handle_points = [
            ("surface_a", points[0], "corner"),
            ("surface_b", points[1], "corner"),
            ("surface_c", points[2], "corner"),
            ("surface_d", points[3], "corner"),
            ("surface_t", points[4], "curve"),
            ("surface_k", points[5], "curve"),
        ]
        for name, image_point, kind in handle_points:
            px, py = self.image_to_preview_point(*image_point)
            box = (px - 7, py - 7, px + 7, py + 7)
            self.selected_layer_handle_boxes[name] = box
            if kind == "curve":
                self.canvas.create_oval(
                    *box,
                    fill="#fff4cc",
                    outline="#f59f00",
                    width=2,
                    tags=("selection",),
                )
            else:
                self.canvas.create_rectangle(
                    *box,
                    fill="#ffffff",
                    outline="#0d6efd",
                    width=2,
                    tags=("selection",),
                )

    def draw_mesh_outline(self, layer: ImageLayer) -> None:
        points = self.mesh_points_for_layer(layer)
        if points is None:
            return
        columns = layer.mesh_columns
        rows = layer.mesh_rows
        self.selected_layer_polygon = [
            self.image_to_preview_point(x, y) for x, y in self.mesh_outline_polygon(layer)
        ]
        if self.selected_layer_polygon:
            self.canvas.create_line(
                self.selected_layer_polygon + [self.selected_layer_polygon[0]],
                fill="#0d6efd",
                width=2,
                tags=("selection",),
            )
        show_mesh_details = bool(
            self.transform_mode is not None and self.transform_mode.startswith("mesh:")
        )
        if not show_mesh_details:
            corner_indices = {
                0,
                columns - 1,
                rows * columns - 1,
                (rows - 1) * columns,
            }
            for index in corner_indices:
                if index < 0 or index >= len(points):
                    continue
                px, py = self.image_to_preview_point(*points[index])
                box = (px - 6, py - 6, px + 6, py + 6)
                self.selected_layer_handle_boxes[f"mesh_{index}"] = box
                self.canvas.create_oval(
                    *box,
                    fill="#ffffff",
                    outline="#0d6efd",
                    width=2,
                    tags=("selection",),
                )
            return
        samples = max(12, (max(columns, rows) - 1) * 8)
        for row in range(rows):
            v = row / (rows - 1)
            line = [
                self.image_to_preview_point(
                    *self.mesh_uv_point(points, columns, rows, index / samples, v)
                )
                for index in range(samples + 1)
            ]
            is_edge = row in (0, rows - 1)
            self.canvas.create_line(
                line,
                fill="#0d6efd" if is_edge else "#66a6ff",
                width=2 if is_edge else 1,
                dash=() if is_edge else (3, 3),
                tags=("selection",),
            )
        for column in range(columns):
            u = column / (columns - 1)
            line = [
                self.image_to_preview_point(
                    *self.mesh_uv_point(points, columns, rows, u, index / samples)
                )
                for index in range(samples + 1)
            ]
            is_edge = column in (0, columns - 1)
            self.canvas.create_line(
                line,
                fill="#0d6efd" if is_edge else "#66a6ff",
                width=2 if is_edge else 1,
                dash=() if is_edge else (3, 3),
                tags=("selection",),
            )
        for index, image_point in enumerate(points):
            px, py = self.image_to_preview_point(*image_point)
            box = (px - 6, py - 6, px + 6, py + 6)
            self.selected_layer_handle_boxes[f"mesh_{index}"] = box
            self.canvas.create_oval(
                *box,
                fill="#ffffff",
                outline="#0d6efd",
                width=2,
                tags=("selection",),
            )

    def update_selection_display(self) -> None:
        self.canvas.delete("selection")
        self.draw_selected_outline()

    def image_to_preview_point(self, image_x: float, image_y: float) -> tuple[int, int]:
        x, y, _width, _height = self.preview_bounds
        return (
            x + int(round(image_x * self.preview_scale)),
            y + int(round(image_y * self.preview_scale)),
        )

    def layer_corners(self, layer: ImageLayer) -> list[tuple[float, float]]:
        if layer.mesh_points is not None and layer.mesh_columns >= 2 and layer.mesh_rows >= 2:
            columns = layer.mesh_columns
            rows = layer.mesh_rows
            return [
                tuple(layer.mesh_points[0]),
                tuple(layer.mesh_points[columns - 1]),
                tuple(layer.mesh_points[rows * columns - 1]),
                tuple(layer.mesh_points[(rows - 1) * columns]),
            ]
        if layer.surface_points is not None and len(layer.surface_points) >= 4:
            return [tuple(point) for point in layer.surface_points[:4]]
        if layer.quad is not None:
            return [tuple(point) for point in layer.quad]
        center_x = layer.x + layer.width / 2
        center_y = layer.y + layer.height / 2
        half_width = layer.width / 2
        half_height = layer.height / 2
        return [
            self.rotated_local_to_image(center_x, center_y, -half_width, -half_height, layer.rotation),
            self.rotated_local_to_image(center_x, center_y, half_width, -half_height, layer.rotation),
            self.rotated_local_to_image(center_x, center_y, half_width, half_height, layer.rotation),
            self.rotated_local_to_image(center_x, center_y, -half_width, half_height, layer.rotation),
        ]

    def rotated_local_to_image(
        self, center_x: float, center_y: float, local_x: float, local_y: float, rotation: float
    ) -> tuple[float, float]:
        angle = math.radians(rotation)
        cos_value = math.cos(angle)
        sin_value = math.sin(angle)
        return (
            center_x + local_x * cos_value + local_y * sin_value,
            center_y - local_x * sin_value + local_y * cos_value,
        )

    def display_size(self, image: Image.Image, max_width: int, max_height: int) -> tuple[int, int]:
        fit_scale = min(max_width / image.width, max_height / image.height)
        fit_scale = max(0.02, min(1.0, fit_scale))
        scale = fit_scale if self.fit_preview_to_window else self.preview_zoom
        scale = max(0.02, min(8.0, scale))
        self.preview_scale = scale
        self.zoom_text.set(f"{max(1, int(round(scale * 100)))}%")
        return (max(1, int(image.width * scale)), max(1, int(image.height * scale)))

    def zoom_preview(self, factor: float) -> None:
        self.fit_preview_to_window = False
        self.preview_zoom = max(0.02, min(8.0, self.preview_scale * factor))
        self.request_render_preview(40)

    def adjust_view_or_layer(self, factor: float) -> None:
        if self.selected_editable_layer_index() is not None:
            self.scale_selected_layer(factor)
            return
        self.zoom_preview(factor)

    def reset_preview_zoom(self) -> None:
        self.fit_preview_to_window = False
        self.preview_zoom = 1.0
        self.request_render_preview(40)

    def fit_preview(self) -> None:
        self.fit_preview_to_window = True
        self.request_render_preview(40)

    def begin_drag_layer(self, event: tk.Event) -> None:
        self.drag_offset = None
        self.transform_mode = None
        self.transform_start_pointer = None
        self.transform_start_layer = None
        self.transform_start_quad = None
        self.transform_start_surface = None
        self.transform_start_mesh = None
        self.resize_anchor_point = None
        self.resize_anchor_local = None
        self.resize_start_vector = None
        canvas_x = int(self.canvas.canvasx(event.x))
        canvas_y = int(self.canvas.canvasy(event.y))
        handle = self.hit_test_handle(canvas_x, canvas_y)
        point = self.canvas_to_image_unclamped(canvas_x, canvas_y)
        if (
            handle is not None
            and point is not None
            and self.selected_layer is not None
            and self.selected_layer < len(self.layers)
        ):
            layer = self.layers[self.selected_layer]
            if layer.locked:
                return
            self.transform_start_pointer = point
            self.transform_start_layer = (
                layer.x,
                layer.y,
                layer.width,
                layer.height,
                layer.rotation,
            )
            self.transform_start_quad = (
                [tuple(value) for value in layer.quad] if layer.quad is not None else None
            )
            self.transform_start_surface = (
                [tuple(value) for value in layer.surface_points]
                if layer.surface_points is not None
                else None
            )
            self.transform_start_mesh = (
                [tuple(value) for value in layer.mesh_points]
                if layer.mesh_points is not None
                else None
            )
            if handle.startswith("mesh_"):
                self.pending_undo_snapshot = self.capture_state()
                self.transform_mode = f"mesh:{handle}"
                return
            if handle.startswith("surface_"):
                self.pending_undo_snapshot = self.capture_state()
                self.transform_mode = f"surface:{handle}"
                return
            if handle == "rotate":
                self.pending_undo_snapshot = self.capture_state()
                self.transform_mode = "rotate"
                self.transform_start_angle = self.pointer_angle(layer, point)
                return
            if self.perspective_enabled.get():
                self.pending_undo_snapshot = self.capture_state()
                self.ensure_layer_quad(layer)
                self.transform_start_quad = [tuple(value) for value in layer.quad or []]
                self.transform_mode = f"distort:{handle}"
                return
            self.pending_undo_snapshot = self.capture_state()
            self.transform_mode = f"resize:{handle}"
            self.prepare_resize(handle, layer)
            return

        strict_point = self.preview_to_image(canvas_x, canvas_y)
        if strict_point is None:
            return
        self.select_top_layer_at_point(strict_point[0], strict_point[1])
        if self.selected_layer is None or self.selected_layer >= len(self.layers):
            return
        layer = self.layers[self.selected_layer]
        if layer.locked:
            return
        x, y = strict_point
        if self.point_inside_layer(layer, x, y):
            self.transform_mode = "move"
            self.transform_start_pointer = strict_point
            self.transform_start_layer = (
                layer.x,
                layer.y,
                layer.width,
                layer.height,
                layer.rotation,
            )
            self.transform_start_quad = (
                [tuple(value) for value in layer.quad] if layer.quad is not None else None
            )
            self.transform_start_surface = (
                [tuple(value) for value in layer.surface_points]
                if layer.surface_points is not None
                else None
            )
            self.transform_start_mesh = (
                [tuple(value) for value in layer.mesh_points]
                if layer.mesh_points is not None
                else None
            )
            self.pending_undo_snapshot = self.capture_state()
            self.drag_offset = (x - layer.x, y - layer.y)

    def drag_layer(self, event: tk.Event) -> None:
        if self.transform_mode is None or self.selected_layer is None or self.base_image is None:
            return
        canvas_x = int(self.canvas.canvasx(event.x))
        canvas_y = int(self.canvas.canvasy(event.y))
        point = self.canvas_to_image_unclamped(canvas_x, canvas_y)
        if point is None:
            return
        layer = self.layers[self.selected_layer]
        if layer.locked or self.transform_start_layer is None:
            return
        if self.transform_mode == "move":
            if self.transform_start_pointer is None:
                return
            dx = point[0] - self.transform_start_pointer[0]
            dy = point[1] - self.transform_start_pointer[1]
            if layer.mesh_points is not None and self.transform_start_mesh is not None:
                layer.mesh_points = [(x + dx, y + dy) for x, y in self.transform_start_mesh]
                layer.x = self.transform_start_layer[0] + dx
                layer.y = self.transform_start_layer[1] + dy
            elif layer.quad is not None and self.transform_start_quad is not None:
                layer.quad = [(x + dx, y + dy) for x, y in self.transform_start_quad]
                if layer.surface_points is not None and self.transform_start_surface is not None:
                    layer.surface_points = [
                        (x + dx, y + dy) for x, y in self.transform_start_surface
                    ]
                layer.x = self.transform_start_layer[0] + dx
                layer.y = self.transform_start_layer[1] + dy
            elif self.drag_offset is not None:
                layer.x = point[0] - self.drag_offset[0]
                layer.y = point[1] - self.drag_offset[1]
        elif self.transform_mode.startswith("surface:"):
            handle = self.transform_mode.split(":", 1)[1]
            self.move_surface_handle(layer, handle, point)
        elif self.transform_mode.startswith("mesh:"):
            handle = self.transform_mode.split(":", 1)[1]
            self.move_mesh_handle(layer, handle, point)
        elif self.transform_mode.startswith("resize:"):
            self.resize_selected_layer(layer, point)
        elif self.transform_mode.startswith("distort:"):
            handle = self.transform_mode.split(":", 1)[1]
            self.distort_selected_layer(layer, handle, point)
        elif self.transform_mode == "rotate":
            self.rotate_selected_layer(layer, point)
        self.preview_is_draft = True
        self.update_apply_button()
        self.update_selection_display()

    def end_drag_layer(self, _event: tk.Event) -> None:
        changed = (
            self.pending_undo_snapshot is not None
            and self.state_signature(self.pending_undo_snapshot)
            != self.state_signature(self.capture_state())
        )
        self.push_undo_if_changed(self.pending_undo_snapshot)
        self.pending_undo_snapshot = None
        self.drag_offset = None
        self.transform_mode = None
        self.transform_start_pointer = None
        self.transform_start_layer = None
        self.transform_start_quad = None
        self.transform_start_surface = None
        self.transform_start_mesh = None
        self.resize_anchor_point = None
        self.resize_anchor_local = None
        self.resize_start_vector = None
        if changed:
            self.mark_preview_dirty()
            self.request_render_preview(40, draft=True)

    def preview_to_image(self, canvas_x: int, canvas_y: int) -> Optional[tuple[int, int]]:
        if self.base_image is None:
            return None
        x, y, width, height = self.preview_bounds
        if width <= 0 or height <= 0:
            return None
        local_x = canvas_x - x
        local_y = canvas_y - y
        if local_x < 0 or local_y < 0 or local_x >= width or local_y >= height:
            return None
        return (
            max(0, min(self.base_image.width - 1, int(local_x / self.preview_scale))),
            max(0, min(self.base_image.height - 1, int(local_y / self.preview_scale))),
        )

    def canvas_to_image_unclamped(self, canvas_x: int, canvas_y: int) -> Optional[tuple[int, int]]:
        if self.base_image is None or self.preview_scale <= 0:
            return None
        x, y, width, height = self.preview_bounds
        if width <= 0 or height <= 0:
            return None
        return (
            int(round((canvas_x - x) / self.preview_scale)),
            int(round((canvas_y - y) / self.preview_scale)),
        )

    def hit_test_handle(self, canvas_x: int, canvas_y: int) -> Optional[str]:
        for name, box in self.selected_layer_handle_boxes.items():
            if not name.startswith("mesh_"):
                continue
            left, top, right, bottom = box
            if left <= canvas_x <= right and top <= canvas_y <= bottom:
                return name
        for name in (
            "surface_t",
            "surface_k",
            "surface_a",
            "surface_b",
            "surface_c",
            "surface_d",
        ):
            box = self.selected_layer_handle_boxes.get(name)
            if box is None:
                continue
            left, top, right, bottom = box
            if left <= canvas_x <= right and top <= canvas_y <= bottom:
                return name
        for name in ("rotate", "nw", "ne", "se", "sw"):
            box = self.selected_layer_handle_boxes.get(name)
            if box is None:
                continue
            left, top, right, bottom = box
            if left <= canvas_x <= right and top <= canvas_y <= bottom:
                return name
        return None

    def select_top_layer_at_point(self, image_x: int, image_y: int) -> None:
        for index in reversed(range(len(self.layers))):
            layer = self.layers[index]
            if layer.locked or not layer.visible:
                continue
            if self.point_inside_layer(layer, image_x, image_y):
                if index != self.selected_layer:
                    self.selected_layer = index
                    self.sync_selected_layer_controls()
                    self.refresh_layers()
                    self.update_selection_display()
                return

    def point_inside_layer(self, layer: ImageLayer, image_x: float, image_y: float) -> bool:
        if layer.mesh_points is not None:
            return self.point_in_polygon(image_x, image_y, self.mesh_outline_polygon(layer))
        if layer.surface_points is not None:
            return self.point_in_polygon(
                image_x, image_y, self.surface_outline_polygon(layer, samples=16)
            )
        if layer.quad is not None:
            return self.point_in_polygon(image_x, image_y, layer.quad)
        center_x = layer.x + layer.width / 2
        center_y = layer.y + layer.height / 2
        dx = image_x - center_x
        dy = image_y - center_y
        angle = math.radians(layer.rotation)
        cos_value = math.cos(angle)
        sin_value = math.sin(angle)
        local_x = dx * cos_value - dy * sin_value
        local_y = dx * sin_value + dy * cos_value
        return abs(local_x) <= layer.width / 2 and abs(local_y) <= layer.height / 2

    def surface_outline_polygon(
        self, layer: ImageLayer, samples: int = 16
    ) -> list[tuple[float, float]]:
        points = self.surface_points_for_layer(layer)
        if points is None:
            return self.layer_corners(layer)
        samples = max(4, samples)
        top = [self.surface_uv_point(points, index / samples, 0.0) for index in range(samples + 1)]
        bottom = [
            self.surface_uv_point(points, index / samples, 1.0)
            for index in range(samples, -1, -1)
        ]
        return top + bottom

    def mesh_outline_polygon(self, layer: ImageLayer) -> list[tuple[float, float]]:
        points = self.mesh_points_for_layer(layer)
        if points is None:
            return self.layer_corners(layer)
        columns = layer.mesh_columns
        rows = layer.mesh_rows
        samples = max(8, (max(columns, rows) - 1) * 6)
        top = [
            self.mesh_uv_point(points, columns, rows, index / samples, 0.0)
            for index in range(samples + 1)
        ]
        right = [
            self.mesh_uv_point(points, columns, rows, 1.0, index / samples)
            for index in range(1, samples + 1)
        ]
        bottom = [
            self.mesh_uv_point(points, columns, rows, index / samples, 1.0)
            for index in range(samples - 1, -1, -1)
        ]
        left = [
            self.mesh_uv_point(points, columns, rows, 0.0, index / samples)
            for index in range(samples - 1, 0, -1)
        ]
        return top + right + bottom + left

    def point_in_polygon(
        self, image_x: float, image_y: float, polygon: list[tuple[float, float]]
    ) -> bool:
        inside = False
        previous_x, previous_y = polygon[-1]
        for current_x, current_y in polygon:
            intersects = (current_y > image_y) != (previous_y > image_y)
            if intersects:
                boundary_x = (previous_x - current_x) * (image_y - current_y) / (
                    previous_y - current_y
                ) + current_x
                if image_x < boundary_x:
                    inside = not inside
            previous_x, previous_y = current_x, current_y
        return inside

    def pointer_angle(self, layer: ImageLayer, point: tuple[int, int]) -> float:
        if layer.quad is not None:
            center_x, center_y = self.quad_center(layer.quad)
        else:
            center_x = layer.x + layer.width / 2
            center_y = layer.y + layer.height / 2
        return math.atan2(center_y - point[1], point[0] - center_x)

    def ensure_layer_quad(self, layer: ImageLayer) -> None:
        if layer.quad is not None:
            return
        layer.quad = self.layer_corners(layer)
        layer.rotation = 0.0
        self.update_layer_bounds_from_quad(layer)

    def ensure_surface_points(self, layer: ImageLayer) -> None:
        if layer.surface_points is not None and len(layer.surface_points) >= 6:
            return
        corners = self.layer_corners(layer)
        a, b, c, d = corners[:4]
        top_control = self.midpoint(a, b)
        bottom_control = self.midpoint(d, c)
        layer.surface_points = [a, b, c, d, top_control, bottom_control]
        layer.quad = [a, b, c, d]
        layer.mesh_points = None
        layer.mesh_columns = 0
        layer.mesh_rows = 0
        layer.rotation = 0.0
        self.update_layer_bounds_from_quad(layer)

    def ensure_mesh_points(self, layer: ImageLayer, columns: int = 4, rows: int = 4) -> None:
        if (
            layer.mesh_points is not None
            and layer.mesh_columns == columns
            and layer.mesh_rows == rows
            and len(layer.mesh_points) == columns * rows
        ):
            return
        a, b, c, d = self.layer_corners(layer)[:4]
        points: list[tuple[float, float]] = []
        for row in range(rows):
            v = row / (rows - 1)
            left = (a[0] + (d[0] - a[0]) * v, a[1] + (d[1] - a[1]) * v)
            right = (b[0] + (c[0] - b[0]) * v, b[1] + (c[1] - b[1]) * v)
            for column in range(columns):
                u = column / (columns - 1)
                points.append(
                    (
                        left[0] + (right[0] - left[0]) * u,
                        left[1] + (right[1] - left[1]) * u,
                    )
                )
        layer.mesh_points = points
        layer.mesh_columns = columns
        layer.mesh_rows = rows
        layer.quad = None
        layer.surface_points = None
        layer.rotation = 0.0
        self.update_layer_bounds_from_mesh(layer)

    def update_layer_bounds_from_mesh(self, layer: ImageLayer) -> None:
        points = self.mesh_points_for_layer(layer)
        if points is None:
            return
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        layer.x = int(round(min(xs)))
        layer.y = int(round(min(ys)))

    def sync_surface_quad(self, layer: ImageLayer) -> None:
        if layer.surface_points is None or len(layer.surface_points) < 4:
            return
        layer.quad = [tuple(point) for point in layer.surface_points[:4]]
        self.update_layer_bounds_from_quad(layer)

    def midpoint(
        self, first: tuple[float, float], second: tuple[float, float]
    ) -> tuple[float, float]:
        return ((first[0] + second[0]) / 2, (first[1] + second[1]) / 2)

    def quad_center(self, quad: list[tuple[float, float]]) -> tuple[float, float]:
        return (
            sum(point[0] for point in quad) / len(quad),
            sum(point[1] for point in quad) / len(quad),
        )

    def update_layer_bounds_from_quad(self, layer: ImageLayer) -> None:
        if layer.quad is None:
            return
        xs = [point[0] for point in layer.quad]
        ys = [point[1] for point in layer.quad]
        layer.x = int(round(min(xs)))
        layer.y = int(round(min(ys)))

    def move_surface_handle(
        self, layer: ImageLayer, handle: str, point: tuple[int, int]
    ) -> None:
        if self.transform_start_surface is None:
            return
        index_by_handle = {
            "surface_a": 0,
            "surface_b": 1,
            "surface_c": 2,
            "surface_d": 3,
            "surface_t": 4,
            "surface_k": 5,
        }
        point_index = index_by_handle.get(handle)
        if point_index is None:
            return
        surface = [tuple(value) for value in self.transform_start_surface]
        surface[point_index] = (float(point[0]), float(point[1]))
        layer.surface_points = surface
        self.sync_surface_quad(layer)

    def move_mesh_handle(self, layer: ImageLayer, handle: str, point: tuple[int, int]) -> None:
        if self.transform_start_mesh is None:
            return
        try:
            point_index = int(handle.split("_", 1)[1])
        except (IndexError, ValueError):
            return
        if point_index < 0 or point_index >= len(self.transform_start_mesh):
            return
        mesh = [tuple(value) for value in self.transform_start_mesh]
        mesh[point_index] = (float(point[0]), float(point[1]))
        layer.mesh_points = mesh
        self.update_layer_bounds_from_mesh(layer)


    def prepare_resize(self, handle: str, layer: ImageLayer) -> None:
        assert self.transform_start_layer is not None
        start_x, start_y, start_width, start_height, start_rotation = self.transform_start_layer
        center_x = start_x + start_width / 2
        center_y = start_y + start_height / 2
        opposite = {"nw": "se", "ne": "sw", "se": "nw", "sw": "ne"}[handle]
        anchor_local = self.corner_local(opposite, start_width, start_height)
        handle_local = self.corner_local(handle, start_width, start_height)
        anchor_point = self.rotated_local_to_image(
            center_x, center_y, anchor_local[0], anchor_local[1], start_rotation
        )
        handle_point = self.rotated_local_to_image(
            center_x, center_y, handle_local[0], handle_local[1], start_rotation
        )
        self.resize_anchor_point = anchor_point
        self.resize_anchor_local = anchor_local
        self.resize_start_vector = (
            handle_point[0] - anchor_point[0],
            handle_point[1] - anchor_point[1],
        )

    def corner_local(self, handle: str, width: int, height: int) -> tuple[float, float]:
        half_width = width / 2
        half_height = height / 2
        return {
            "nw": (-half_width, -half_height),
            "ne": (half_width, -half_height),
            "se": (half_width, half_height),
            "sw": (-half_width, half_height),
        }[handle]

    def resize_selected_layer(self, layer: ImageLayer, point: tuple[int, int]) -> None:
        if layer.quad is not None and self.transform_start_quad is not None:
            handle = self.transform_mode.split(":", 1)[1] if self.transform_mode else "se"
            self.resize_quad_layer(layer, handle, point)
            return
        if self.transform_start_layer is None:
            return
        start_x, start_y, start_width, start_height, start_rotation = self.transform_start_layer
        center_x = start_x + start_width / 2
        center_y = start_y + start_height / 2
        handle = self.transform_mode.split(":", 1)[1] if self.transform_mode else "se"
        handle_local_x, handle_local_y = self.corner_local(handle, start_width, start_height)
        handle_point = self.rotated_local_to_image(
            center_x, center_y, handle_local_x, handle_local_y, start_rotation
        )
        start_distance = math.hypot(handle_point[0] - center_x, handle_point[1] - center_y)
        current_distance = math.hypot(point[0] - center_x, point[1] - center_y)
        if start_distance <= 0:
            return
        scale = current_distance / start_distance
        min_scale = max(8 / max(start_width, 1), 8 / max(start_height, 1))
        scale = max(min_scale, scale)
        new_width = max(8, int(round(start_width * scale)))
        new_height = max(8, int(round(start_height * scale)))
        layer.x = int(round(center_x - new_width / 2))
        layer.y = int(round(center_y - new_height / 2))
        layer.width = new_width
        layer.height = new_height
        layer.rotation = start_rotation

    def resize_quad_layer(self, layer: ImageLayer, handle: str, point: tuple[int, int]) -> None:
        if self.transform_start_quad is None or self.transform_start_layer is None:
            return
        index = self.corner_index(handle)
        handle_x, handle_y = self.transform_start_quad[index]
        center_x, center_y = self.quad_center(self.transform_start_quad)
        start_distance = math.hypot(handle_x - center_x, handle_y - center_y)
        current_distance = math.hypot(point[0] - center_x, point[1] - center_y)
        if start_distance <= 0:
            return
        scale = current_distance / start_distance
        start_width = self.transform_start_layer[2]
        start_height = self.transform_start_layer[3]
        min_scale = max(8 / max(start_width, 1), 8 / max(start_height, 1))
        scale = max(min_scale, scale)
        layer.quad = [
            (center_x + (x - center_x) * scale, center_y + (y - center_y) * scale)
            for x, y in self.transform_start_quad
        ]
        layer.width = max(8, int(round(start_width * scale)))
        layer.height = max(8, int(round(start_height * scale)))
        self.update_layer_bounds_from_quad(layer)

    def distort_selected_layer(
        self, layer: ImageLayer, handle: str, point: tuple[int, int]
    ) -> None:
        if self.transform_start_quad is None:
            return
        quad = [tuple(value) for value in self.transform_start_quad]
        quad[self.corner_index(handle)] = (float(point[0]), float(point[1]))
        layer.quad = quad
        layer.rotation = 0.0
        self.update_layer_bounds_from_quad(layer)

    def corner_index(self, handle: str) -> int:
        return {"nw": 0, "ne": 1, "se": 2, "sw": 3}[handle]

    def rotate_selected_layer(self, layer: ImageLayer, point: tuple[int, int]) -> None:
        if self.transform_start_layer is None:
            return
        _start_x, _start_y, _start_width, _start_height, start_rotation = (
            self.transform_start_layer
        )
        current_angle = self.pointer_angle(layer, point)
        delta = math.degrees(current_angle - self.transform_start_angle)
        if layer.quad is not None and self.transform_start_quad is not None:
            center_x, center_y = self.quad_center(self.transform_start_quad)
            layer.quad = [
                self.rotated_local_to_image(center_x, center_y, x - center_x, y - center_y, delta)
                for x, y in self.transform_start_quad
            ]
            self.update_layer_bounds_from_quad(layer)
            return
        layer.rotation = (start_rotation + delta) % 360

    def base_layer_index(self) -> Optional[int]:
        for index, layer in enumerate(self.layers):
            if layer.is_base:
                return index
        return None

    def first_content_layer_index(self) -> int:
        base_index = self.base_layer_index()
        return base_index + 1 if base_index is not None else 0

    def normalize_layer_order(self) -> None:
        if not self.layers:
            self.selected_layer = None
            return
        selected_layer = (
            self.layers[self.selected_layer]
            if self.selected_layer is not None and 0 <= self.selected_layer < len(self.layers)
            else None
        )
        base_index = self.base_layer_index()
        if base_index is not None and base_index != 0:
            base_layer = self.layers.pop(base_index)
            self.layers.insert(0, base_layer)
        if selected_layer is not None and selected_layer in self.layers:
            self.selected_layer = self.layers.index(selected_layer)
        elif self.layers:
            self.selected_layer = min(len(self.layers) - 1, max(0, self.selected_layer or 0))

    def refresh_layers(self) -> None:
        self.normalize_layer_order()
        for child in self.layers_frame.winfo_children():
            child.destroy()
        if not self.layers:
            ttk.Label(self.layers_frame, text=self.t("no_layers"), foreground="#56616d").pack(
                anchor=tk.W
            )
            return
        for index in reversed(range(len(self.layers))):
            layer = self.layers[index]
            selected = index == self.selected_layer
            bg = "#dcecff" if selected else "#ffffff"
            row = tk.Frame(
                self.layers_frame,
                bg=bg,
                highlightthickness=1,
                highlightbackground="#8bb7f0" if selected else "#d7dce2",
                padx=4,
                pady=3,
            )
            row.pack(fill=tk.X, pady=(0, 6))
            row.bind("<Button-1>", lambda _event, value=index: self.select_layer(value))
            row.bind("<Button-3>", lambda event, value=index: self.show_layer_menu(event, value))
            ttk.Button(
                row,
                text="\U0001F441" if layer.visible else "-",
                width=3,
                command=lambda value=index: self.toggle_layer_visibility(value),
            ).pack(side=tk.LEFT)
            label_text = layer.name
            if layer.is_base:
                label_text = f"{layer.name}  {self.t('locked_layer')}"
            elif layer.fit_to_mask:
                label_text = f"{layer.name}  {self.t('masked_layer')}"
            label = tk.Label(row, text=label_text, width=24, anchor=tk.W, bg=bg)
            label.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 6))
            label.bind("<Button-1>", lambda _event, value=index: self.select_layer(value))
            label.bind("<Button-3>", lambda event, value=index: self.show_layer_menu(event, value))
            delete_button = ttk.Button(
                row,
                text="X",
                width=3,
                state=tk.DISABLED if layer.locked else tk.NORMAL,
                command=lambda value=index: self.delete_layer(value),
            )
            delete_button.pack(side=tk.RIGHT)
            ToolTip(delete_button, self.t("delete_layer"))
            front_button = ttk.Button(
                row,
                text="^",
                width=3,
                state=tk.NORMAL if self.can_bring_layer_to_front(index) else tk.DISABLED,
                command=lambda value=index: self.move_layer_to_front(value),
            )
            front_button.pack(side=tk.RIGHT, padx=(3, 0))
            ToolTip(front_button, self.t("bring_to_front"))
            back_button = ttk.Button(
                row,
                text="v",
                width=3,
                state=tk.NORMAL if self.can_send_layer_to_back(index) else tk.DISABLED,
                command=lambda value=index: self.move_layer_to_back(value),
            )
            back_button.pack(side=tk.RIGHT, padx=(3, 0))
            ToolTip(back_button, self.t("send_to_back"))
            duplicate_button = ttk.Button(
                row,
                text="++",
                width=3,
                state=tk.DISABLED if layer.locked else tk.NORMAL,
                command=lambda value=index: self.duplicate_layer(value),
            )
            duplicate_button.pack(side=tk.RIGHT, padx=(3, 0))
            ToolTip(duplicate_button, self.t("duplicate_layer"))

    def show_layer_menu(self, event: tk.Event, index: int) -> None:
        if index < 0 or index >= len(self.layers):
            return
        layer = self.layers[index]
        self.select_layer(index)
        menu = tk.Menu(self, tearoff=False)
        if layer.locked:
            menu.add_command(label=self.t("base_layer_locked"), state=tk.DISABLED)
        else:
            menu.add_command(
                label=self.t("bring_to_front"),
                command=lambda target=layer: self.move_layer_ref_to_front(target),
            )
            menu.add_command(
                label=self.t("send_to_back"),
                command=lambda target=layer: self.move_layer_ref_to_back(target),
            )
            menu.add_command(
                label=self.t("duplicate_layer"),
                command=lambda target=layer: self.duplicate_layer_ref(target),
            )
            menu.add_separator()
            menu.add_command(
                label=self.t("delete_layer"),
                command=lambda target=layer: self.delete_layer_ref(target),
            )
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def show_canvas_layer_menu(self, event: tk.Event) -> None:
        canvas_x = int(self.canvas.canvasx(event.x))
        canvas_y = int(self.canvas.canvasy(event.y))
        point = self.preview_to_image(canvas_x, canvas_y)
        if point is None:
            return
        for index in reversed(range(len(self.layers))):
            layer = self.layers[index]
            if layer.locked or not layer.visible:
                continue
            if self.point_inside_layer(layer, point[0], point[1]):
                self.show_layer_menu(event, index)
                return

    def layer_index_from_ref(self, layer: ImageLayer) -> Optional[int]:
        for index, current_layer in enumerate(self.layers):
            if current_layer is layer:
                return index
        return None

    def can_bring_layer_to_front(self, index: int) -> bool:
        if index < 0 or index >= len(self.layers):
            return False
        return not self.layers[index].locked and index < len(self.layers) - 1

    def can_send_layer_to_back(self, index: int) -> bool:
        if index < 0 or index >= len(self.layers):
            return False
        return not self.layers[index].locked and index > self.first_content_layer_index()

    def move_layer_ref_to_front(self, layer: ImageLayer) -> None:
        index = self.layer_index_from_ref(layer)
        if index is not None:
            self.move_layer_to_front(index)

    def move_layer_ref_to_back(self, layer: ImageLayer) -> None:
        index = self.layer_index_from_ref(layer)
        if index is not None:
            self.move_layer_to_back(index)

    def delete_layer_ref(self, layer: ImageLayer) -> None:
        index = self.layer_index_from_ref(layer)
        if index is not None:
            self.delete_layer(index)

    def duplicate_layer_ref(self, layer: ImageLayer) -> None:
        index = self.layer_index_from_ref(layer)
        if index is not None:
            self.duplicate_layer(index)

    def duplicate_layer(self, index: int) -> None:
        self.normalize_layer_order()
        if index < 0 or index >= len(self.layers):
            return
        source = self.layers[index]
        if source.locked:
            self.status.set(self.t("base_layer_locked"))
            return
        self.push_undo_state()
        duplicate = ImageLayer(
            name=self.duplicate_layer_name(source.name),
            image=source.image,
            x=source.x,
            y=source.y,
            width=source.width,
            height=source.height,
            opacity=source.opacity,
            visible=source.visible,
            mask=source.mask.copy() if source.mask is not None else None,
            fit_to_mask=source.fit_to_mask,
            locked=False,
            is_base=False,
            rotation=source.rotation,
            quad=[tuple(point) for point in source.quad] if source.quad is not None else None,
            cylinder_amount=source.cylinder_amount,
            cylinder_light=source.cylinder_light,
            label_bend=source.label_bend,
            surface_points=[tuple(point) for point in source.surface_points]
            if source.surface_points is not None
            else None,
            mesh_points=[tuple(point) for point in source.mesh_points]
            if source.mesh_points is not None
            else None,
            mesh_columns=source.mesh_columns,
            mesh_rows=source.mesh_rows,
            mesh_fold_strength=source.mesh_fold_strength,
        )
        insert_at = min(len(self.layers), index + 1)
        self.layers.insert(insert_at, duplicate)
        self.selected_layer = insert_at
        self.sync_selected_layer_controls()
        self.status.set(self.t("layer_duplicated"))
        self.refresh_layers()
        self.request_render_preview(10, draft=True)

    def duplicate_layer_name(self, name: str) -> str:
        suffix = self.t("layer_copy_suffix")
        base = f"{name} {suffix}".strip()
        existing = {layer.name for layer in self.layers}
        if base not in existing:
            return base
        counter = 2
        while f"{base} {counter}" in existing:
            counter += 1
        return f"{base} {counter}"

    def can_move_layer(self, index: int, direction: int) -> bool:
        if index < 0 or index >= len(self.layers):
            return False
        if self.layers[index].locked:
            return False
        target = index + direction
        if target < 0 or target >= len(self.layers):
            return False
        if self.layers[target].locked:
            return False
        if target < self.first_content_layer_index():
            return False
        return True

    def move_layer(self, index: int, direction: int) -> None:
        self.normalize_layer_order()
        if not self.can_move_layer(index, direction):
            return
        self.push_undo_state()
        target = index + direction
        self.layers[index], self.layers[target] = self.layers[target], self.layers[index]
        self.selected_layer = target
        self.refresh_layers()
        self.request_render_preview(10, draft=True)

    def move_layer_to_front(self, index: int) -> None:
        self.normalize_layer_order()
        if not self.can_bring_layer_to_front(index):
            return
        self.push_undo_state()
        layer = self.layers.pop(index)
        self.layers.append(layer)
        self.selected_layer = len(self.layers) - 1
        self.refresh_layers()
        self.request_render_preview(10, draft=True)

    def move_layer_to_back(self, index: int) -> None:
        self.normalize_layer_order()
        if not self.can_send_layer_to_back(index):
            return
        self.push_undo_state()
        layer = self.layers.pop(index)
        target = min(self.first_content_layer_index(), len(self.layers))
        self.layers.insert(target, layer)
        self.selected_layer = target
        self.refresh_layers()
        self.request_render_preview(10, draft=True)

    def bring_selected_layer_to_front(self) -> None:
        index = self.selected_editable_layer_index()
        if index is None:
            self.status.set(self.t("no_editable_layer"))
            return
        self.move_layer_to_front(index)

    def send_selected_layer_to_back(self) -> None:
        index = self.selected_editable_layer_index()
        if index is None:
            self.status.set(self.t("no_editable_layer"))
            return
        self.move_layer_to_back(index)

    def scale_selected_layer(self, factor: float) -> None:
        index = self.selected_editable_layer_index()
        if index is None:
            self.status.set(self.t("no_editable_layer"))
            return
        layer = self.layers[index]
        self.selected_layer = index
        self.push_undo_state()
        self.scale_layer(layer, factor)
        self.sync_selected_layer_controls()
        self.status.set(self.t("layer_size_changed"))
        self.refresh_layers()
        self.request_render_preview(10, draft=True)

    def scale_layer(self, layer: ImageLayer, factor: float) -> None:
        factor = max(0.05, min(20.0, factor))
        if layer.mesh_points is not None:
            center_x, center_y = self.quad_center(self.layer_corners(layer))
            layer.mesh_points = [
                (center_x + (x - center_x) * factor, center_y + (y - center_y) * factor)
                for x, y in layer.mesh_points
            ]
            layer.width = max(8, int(round(layer.width * factor)))
            layer.height = max(8, int(round(layer.height * factor)))
            self.update_layer_bounds_from_mesh(layer)
            return
        if layer.surface_points is not None:
            center_x, center_y = self.quad_center(layer.surface_points[:4])
            layer.surface_points = [
                (center_x + (x - center_x) * factor, center_y + (y - center_y) * factor)
                for x, y in layer.surface_points
            ]
            layer.width = max(8, int(round(layer.width * factor)))
            layer.height = max(8, int(round(layer.height * factor)))
            self.sync_surface_quad(layer)
            return
        if layer.quad is not None:
            center_x, center_y = self.quad_center(layer.quad)
            layer.quad = [
                (center_x + (x - center_x) * factor, center_y + (y - center_y) * factor)
                for x, y in layer.quad
            ]
            layer.width = max(8, int(round(layer.width * factor)))
            layer.height = max(8, int(round(layer.height * factor)))
            self.update_layer_bounds_from_quad(layer)
            return
        center_x = layer.x + layer.width / 2
        center_y = layer.y + layer.height / 2
        layer.width = max(8, int(round(layer.width * factor)))
        layer.height = max(8, int(round(layer.height * factor)))
        layer.x = int(round(center_x - layer.width / 2))
        layer.y = int(round(center_y - layer.height / 2))

    def toggle_perspective_mode(self) -> None:
        self.perspective_enabled.set(not self.perspective_enabled.get())
        key = "perspective_mode_enabled" if self.perspective_enabled.get() else "perspective_mode_disabled"
        self.status.set(self.t(key))

    def enable_cylinder_tool(self) -> None:
        index = self.selected_editable_layer_index()
        if index is None:
            self.status.set(self.t("no_editable_layer"))
            return
        layer = self.layers[index]
        self.selected_layer = index
        self.push_undo_state()
        layer.surface_points = None
        layer.mesh_points = None
        layer.mesh_columns = 0
        layer.mesh_rows = 0
        layer.mesh_fold_strength = 0
        if layer.cylinder_amount <= 0:
            layer.cylinder_amount = 60
        if layer.cylinder_light <= 0:
            layer.cylinder_light = 35
        self.sync_selected_layer_controls()
        self.status.set(self.t("cylinder_enabled"))
        self.refresh_layers()
        self.request_render_preview(10, draft=True)

    def enable_label_wrap_tool(self) -> None:
        index = self.selected_editable_layer_index()
        if index is None:
            self.status.set(self.t("no_editable_layer"))
            return
        layer = self.layers[index]
        self.selected_layer = index
        self.push_undo_state()
        layer.surface_points = None
        layer.mesh_points = None
        layer.mesh_columns = 0
        layer.mesh_rows = 0
        layer.mesh_fold_strength = 0
        layer.cylinder_amount = 78
        layer.cylinder_light = 58
        clip_mask = self.build_object_clip_mask()
        if clip_mask is not None:
            if layer.mask is not None:
                existing_mask = layer.mask
                if existing_mask.size != clip_mask.size:
                    existing_mask = existing_mask.resize(clip_mask.size, Image.Resampling.LANCZOS)
                layer.mask = ImageChops.multiply(existing_mask, clip_mask)
            else:
                layer.mask = clip_mask
            layer.fit_to_mask = True
        self.sync_selected_layer_controls()
        self.status.set(self.t("label_wrap_enabled"))
        self.refresh_layers()
        self.request_render_preview(10, draft=True)

    def enable_surface_warp_tool(self) -> None:
        index = self.selected_editable_layer_index()
        if index is None:
            self.status.set(self.t("no_editable_layer"))
            return
        layer = self.layers[index]
        self.selected_layer = index
        self.push_undo_state()
        self.ensure_surface_points(layer)
        layer.cylinder_amount = 0
        layer.label_bend = 0
        layer.mesh_fold_strength = 0
        if layer.cylinder_light <= 0:
            layer.cylinder_light = 45
        self.sync_selected_layer_controls()
        self.status.set(self.t("surface_warp_enabled"))
        self.refresh_layers()
        self.request_render_preview(10, draft=True)

    def enable_mesh_warp_tool(self) -> None:
        index = self.selected_editable_layer_index()
        if index is None:
            self.status.set(self.t("no_editable_layer"))
            return
        layer = self.layers[index]
        self.selected_layer = index
        self.push_undo_state()
        self.ensure_mesh_points(layer, columns=4, rows=4)
        layer.cylinder_amount = 0
        layer.label_bend = 0
        if layer.mesh_fold_strength <= 0:
            layer.mesh_fold_strength = 75
        if layer.cylinder_light <= 0:
            layer.cylinder_light = 45
        self.sync_selected_layer_controls()
        self.status.set(self.t("mesh_warp_enabled"))
        self.refresh_layers()
        self.request_render_preview(10, draft=True)

    def enable_fabric_tool(self) -> None:
        index = self.selected_editable_layer_index()
        if index is None:
            self.status.set(self.t("no_editable_layer"))
            return
        layer = self.layers[index]
        self.selected_layer = index
        self.push_undo_state()
        layer.quad = None
        layer.surface_points = None
        layer.cylinder_amount = 0
        layer.label_bend = 0
        if self.active_mask is not None and self.active_mask.getbbox() is not None:
            left, top, right, bottom = self.active_mask.getbbox()
            layer.x = left
            layer.y = top
            layer.width = max(8, right - left)
            layer.height = max(8, bottom - top)
            layer.mask = self.active_mask.copy()
            layer.fit_to_mask = True
        self.ensure_mesh_points(layer, columns=5, rows=5)
        layer.cylinder_light = max(layer.cylinder_light, 68)
        layer.mesh_fold_strength = max(layer.mesh_fold_strength, 65)
        self.sync_selected_layer_controls()
        self.status.set(self.t("fabric_enabled"))
        self.refresh_layers()
        self.request_render_preview(10, draft=True)

    def reset_selected_warp(self) -> None:
        index = self.selected_editable_layer_index()
        if index is None:
            self.status.set(self.t("no_editable_layer"))
            return
        layer = self.layers[index]
        self.push_undo_state()
        layer.quad = None
        layer.surface_points = None
        layer.mesh_points = None
        layer.mesh_columns = 0
        layer.mesh_rows = 0
        layer.mesh_fold_strength = 0
        layer.rotation = 0.0
        layer.cylinder_amount = 0
        layer.cylinder_light = 35
        layer.label_bend = 0
        self.selected_layer = index
        self.sync_selected_layer_controls()
        self.status.set(self.t("warp_reset"))
        self.refresh_layers()
        self.request_render_preview(10, draft=True)

    def update_selected_cylinder(self) -> None:
        amount = int(float(self.cylinder_value.get()))
        light = int(float(self.cylinder_light_value.get()))
        bend = int(float(self.label_bend_value.get()))
        folds = int(float(self.mesh_fold_value.get()))
        self.cylinder_label.set(f"{amount}%")
        self.cylinder_light_label.set(f"{light}%")
        self.label_bend_label.set(f"{bend}%")
        self.mesh_fold_label.set(f"{folds}%")
        if self.syncing_layer_controls:
            return
        if self.selected_layer is None or self.selected_layer >= len(self.layers):
            return
        layer = self.layers[self.selected_layer]
        if layer.locked:
            return
        if layer.surface_points is not None or layer.mesh_points is not None:
            layer.cylinder_amount = 0
            layer.cylinder_light = light
            layer.label_bend = 0
            layer.mesh_fold_strength = folds if layer.mesh_points is not None else 0
            self.cylinder_value.set(0)
            self.label_bend_value.set(0)
            self.cylinder_label.set("0%")
            self.label_bend_label.set("0%")
        else:
            layer.cylinder_amount = amount
            layer.cylinder_light = light
            layer.label_bend = bend
            layer.mesh_fold_strength = 0
        if self.slider_adjusting:
            self.mark_preview_dirty(update_status=False)
        else:
            self.request_render_preview(120, draft=True)

    def sync_selected_layer_controls(self) -> None:
        self.syncing_layer_controls = True
        if self.selected_layer is None or self.selected_layer >= len(self.layers):
            self.cylinder_value.set(0)
            self.cylinder_light_value.set(35)
            self.label_bend_value.set(0)
            self.mesh_fold_value.set(0)
            self.cylinder_label.set("0%")
            self.cylinder_light_label.set("35%")
            self.label_bend_label.set("0%")
            self.mesh_fold_label.set("0%")
            self.syncing_layer_controls = False
            return
        layer = self.layers[self.selected_layer]
        self.opacity_value.set(layer.opacity)
        self.opacity_label.configure(text=f"{layer.opacity}%")
        has_surface_warp = layer.surface_points is not None or layer.mesh_points is not None
        self.cylinder_value.set(0 if has_surface_warp else layer.cylinder_amount)
        self.cylinder_light_value.set(layer.cylinder_light)
        self.label_bend_value.set(0 if has_surface_warp else layer.label_bend)
        self.mesh_fold_value.set(layer.mesh_fold_strength if layer.mesh_points is not None else 0)
        self.cylinder_label.set(
            "0%" if has_surface_warp else f"{layer.cylinder_amount}%"
        )
        self.cylinder_light_label.set(f"{layer.cylinder_light}%")
        self.label_bend_label.set(
            "0%" if has_surface_warp else f"{layer.label_bend}%"
        )
        self.mesh_fold_label.set(
            f"{layer.mesh_fold_strength}%" if layer.mesh_points is not None else "0%"
        )
        self.syncing_layer_controls = False

    def current_editable_layer_index(self) -> Optional[int]:
        if (
            self.selected_layer is not None
            and 0 <= self.selected_layer < len(self.layers)
            and not self.layers[self.selected_layer].locked
        ):
            return self.selected_layer
        for index in reversed(range(len(self.layers))):
            if not self.layers[index].locked:
                self.selected_layer = index
                return index
        return None

    def selected_editable_layer_index(self) -> Optional[int]:
        if (
            self.selected_layer is not None
            and 0 <= self.selected_layer < len(self.layers)
            and not self.layers[self.selected_layer].locked
        ):
            return self.selected_layer
        return None

    def select_layer(self, index: int) -> None:
        if index < 0 or index >= len(self.layers):
            return
        self.selected_layer = index
        self.sync_selected_layer_controls()
        self.refresh_layers()
        self.update_selection_display()

    def toggle_layer_visibility(self, index: int) -> None:
        if index < 0 or index >= len(self.layers):
            return
        self.push_undo_state()
        self.layers[index].visible = not self.layers[index].visible
        self.refresh_layers()
        self.request_render_preview(10, draft=True)

    def delete_layer(self, index: int) -> None:
        if index < 0 or index >= len(self.layers) or self.layers[index].locked:
            return
        self.push_undo_state()
        del self.layers[index]
        if not self.layers:
            self.selected_layer = None
        elif self.selected_layer is None or self.selected_layer >= len(self.layers):
            self.selected_layer = len(self.layers) - 1
        self.refresh_layers()
        self.request_render_preview(10, draft=True)

    def update_selected_opacity(self) -> None:
        value = int(float(self.opacity_value.get()))
        self.opacity_label.configure(text=f"{value}%")
        if self.syncing_layer_controls:
            return
        if self.selected_layer is None or self.selected_layer >= len(self.layers):
            return
        self.layers[self.selected_layer].opacity = value
        if self.slider_adjusting:
            self.mark_preview_dirty(update_status=False)
        else:
            self.request_render_preview(120, draft=True)

    def send_to_module(self, module_id: str) -> None:
        image = self.compose_result()
        if image is None:
            messagebox.showinfo(self.t("app_name"), self.t("load_base_first"))
            return
        if self.open_image_callback is None:
            messagebox.showinfo(self.t("app_name"), self.t("send_unavailable"))
            return
        folder = ensure_transfer_dir()
        source_stem = self.base_path.stem if self.base_path else "mockup_result"
        target = unique_png_path(folder, f"{source_stem}_mockup")
        image.save(target)
        self.open_image_callback(module_id, target)
        self.status.set(f"{self.t('sent_to_module')}: {target.name}")

    def save_result(self) -> None:
        image = self.compose_result()
        if image is None:
            messagebox.showinfo(self.t("app_name"), self.t("load_base_first"))
            return
        target = filedialog.asksaveasfilename(
            title=self.t("save_result"),
            defaultextension=".png",
            filetypes=[("PNG", "*.png"), ("All files", "*.*")],
        )
        if not target:
            return
        image.save(target)
        self.status.set(f"{self.t('result_saved')}: {target}")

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
