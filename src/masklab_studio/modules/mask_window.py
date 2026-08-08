from __future__ import annotations

import tkinter as tk
from collections import deque
from datetime import datetime
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk
from typing import Callable, Optional

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps, ImageTk

from ..project_store import (
    ensure_mask_library_dir,
    ensure_mockup_library_dir,
    ensure_transfer_dir,
    unique_folder_path,
    unique_png_path,
    write_metadata,
)
from ..window_state import is_maximized, maximize_window, open_over_parent, restore_window


class MaskWorkspace(tk.Toplevel):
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
        self.source_image: Optional[Image.Image] = None
        self.remove_mask: Optional[Image.Image] = None
        self.protect_mask: Optional[Image.Image] = None
        self.edge_map: Optional[Image.Image] = None
        self.current_path: Optional[Path] = None
        self.preview_photo: Optional[ImageTk.PhotoImage] = None
        self.preview_source_cache: Optional[Image.Image] = None
        self.preview_source_cache_key: Optional[tuple[int, int]] = None
        self.preview_bounds = (0, 0, 0, 0)
        self.preview_scale = 1.0
        self.render_pending = False
        self.render_after_id: Optional[str] = None
        self.undo_stack: list[tuple[tuple[int, int, int, int], Image.Image, Image.Image]] = []
        self.max_undo = 80
        self.active_stroke_mode: Optional[str] = None
        self.pending_stroke_points: list[tuple[int, int]] = []
        self.pending_canvas_points: list[tuple[int, int]] = []
        self.stroke_start_point: Optional[tuple[int, int]] = None
        self.stroke_start_canvas_point: Optional[tuple[int, int]] = None

        self.brush_size = tk.IntVar(value=30)
        self.smart_tolerance = tk.IntVar(value=34)
        self.edge_sensitivity = tk.IntVar(value=120)
        self.manual_mode = tk.StringVar(value="remove")
        self.edge_snap = tk.BooleanVar(value=True)
        self.show_result = tk.BooleanVar(value=False)
        self.remove_overlay_color = "#e53935"
        self.protect_overlay_color = "#18a558"
        self.mask_overlay_opacity = tk.IntVar(value=47)
        self.mask_overlay_opacity_text = tk.StringVar(value="47%")
        self.fit_to_window = True
        self.zoom_scale = 1.0
        self.zoom_text = tk.StringVar(value=self.t("fit_view"))

        self.title(self.t("module_masks_title"))
        self.geometry("1040x700")
        self.minsize(860, 560)
        open_over_parent(self, master, maximize=True)
        self.bind("<Control-z>", lambda _event: self.undo_last())

        root = ttk.Frame(self, padding=10)
        root.pack(fill=tk.BOTH, expand=True)

        toolbar = ttk.Frame(root)
        toolbar.pack(fill=tk.X, pady=(0, 8))
        ttk.Button(toolbar, text=self.t("load_image"), command=self.load_image).pack(side=tk.LEFT)
        ttk.Button(toolbar, text=self.t("save_png"), command=self.save_png).pack(
            side=tk.LEFT, padx=(6, 0)
        )
        self.undo_button = ttk.Button(
            toolbar, text=self.t("undo"), command=self.undo_last, state=tk.DISABLED
        )
        self.undo_button.pack(side=tk.LEFT, padx=(6, 0))
        ttk.Separator(toolbar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=10)
        ttk.Button(toolbar, text="-", width=3, command=self.zoom_out).pack(side=tk.LEFT)
        ttk.Label(toolbar, textvariable=self.zoom_text, width=11, anchor=tk.CENTER).pack(
            side=tk.LEFT, padx=4
        )
        ttk.Button(toolbar, text="+", width=3, command=self.zoom_in).pack(side=tk.LEFT)
        ttk.Button(toolbar, text="100%", command=self.zoom_actual).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(toolbar, text=self.t("fit_view"), command=self.zoom_fit).pack(
            side=tk.LEFT, padx=(6, 0)
        )
        self.window_size_button = ttk.Button(
            toolbar, text=self.t("normal_window"), command=self.toggle_window_size
        )
        self.after(220, self.update_window_size_button)
        ttk.Checkbutton(
            toolbar,
            text=self.t("show_result"),
            variable=self.show_result,
            command=self.render_preview,
        ).pack(side=tk.LEFT, padx=(12, 0))
        self.create_toolbar_menu(toolbar).pack(side=tk.RIGHT, padx=(8, 0))

        body = ttk.PanedWindow(root, orient=tk.HORIZONTAL)
        body.pack(fill=tk.BOTH, expand=True)

        canvas_frame = ttk.LabelFrame(body, text=self.t("module_preview"), padding=8)
        canvas_frame.rowconfigure(0, weight=1)
        canvas_frame.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(
            canvas_frame,
            bg="#eef1f4",
            highlightthickness=0,
            xscrollincrement=1,
            yscrollincrement=1,
        )
        self.v_scroll = ttk.Scrollbar(canvas_frame, orient=tk.VERTICAL, command=self.canvas.yview)
        self.h_scroll = ttk.Scrollbar(canvas_frame, orient=tk.HORIZONTAL, command=self.canvas.xview)
        self.canvas.configure(xscrollcommand=self.h_scroll.set, yscrollcommand=self.v_scroll.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.v_scroll.grid(row=0, column=1, sticky="ns")
        self.h_scroll.grid(row=1, column=0, sticky="ew")
        self.canvas.bind("<Configure>", lambda _event: self.render_preview())
        self.canvas.bind("<ButtonPress-1>", self.begin_selected_stroke)
        self.canvas.bind("<B1-Motion>", self.continue_stroke)
        self.canvas.bind("<ButtonRelease-1>", self.end_stroke)
        self.canvas.bind("<ButtonPress-3>", self.begin_restore_stroke)
        self.canvas.bind("<B3-Motion>", self.continue_stroke)
        self.canvas.bind("<ButtonRelease-3>", self.end_stroke)
        self.canvas.bind("<MouseWheel>", self.on_mouse_wheel)
        body.add(canvas_frame, weight=4)

        side = ttk.Frame(body, padding=10)
        body.add(side, weight=1)

        ttk.Label(side, text=self.t("mask_tools"), font=("Segoe UI", 12, "bold")).pack(anchor=tk.W)
        modes = ttk.Frame(side)
        modes.pack(fill=tk.X, pady=(8, 10))
        ttk.Radiobutton(
            modes,
            text=self.t("paint_remove"),
            value="remove",
            variable=self.manual_mode,
        ).pack(anchor=tk.W)
        ttk.Radiobutton(
            modes,
            text=self.t("smart_remove"),
            value="smart_remove",
            variable=self.manual_mode,
        ).pack(anchor=tk.W)
        ttk.Radiobutton(
            modes,
            text=self.t("paint_protect"),
            value="protect",
            variable=self.manual_mode,
        ).pack(anchor=tk.W)
        ttk.Radiobutton(
            modes,
            text=self.t("restore_mask"),
            value="restore",
            variable=self.manual_mode,
        ).pack(anchor=tk.W)
        self._add_scale(side, "brush_size", self.brush_size, 3, 160)
        self._add_scale(side, "tolerance", self.smart_tolerance, 5, 120)
        ttk.Checkbutton(
            side,
            text=self.t("snap_to_edges"),
            variable=self.edge_snap,
        ).pack(anchor=tk.W, pady=(2, 8))
        self._add_scale(side, "edge_sensitivity", self.edge_sensitivity, 10, 180)

        ttk.Separator(side).pack(fill=tk.X, pady=14)
        ttk.Label(side, text=self.t("mask_preview_legend"), font=("Segoe UI", 11, "bold")).pack(
            anchor=tk.W
        )
        self._mask_color_row(side)
        self._add_scale(
            side,
            "mask_overlay_opacity",
            self.mask_overlay_opacity,
            10,
            90,
            command=lambda _value: self.update_mask_overlay_opacity(),
            value_text=self.mask_overlay_opacity_text,
        )
        self._protect_color_row(side)
        ttk.Label(
            side,
            text=self.t("mask_module_hint"),
            wraplength=250,
            foreground="#56616d",
        ).pack(anchor=tk.W, pady=(8, 0))

        self.status = tk.StringVar(value=self.t("load_image_to_start"))
        ttk.Label(root, textvariable=self.status, foreground="#56616d").pack(anchor=tk.W, pady=(8, 0))
        if initial_image_path is not None:
            self.after(120, lambda: self.load_image_path(initial_image_path))

    def create_toolbar_menu(self, parent: ttk.Frame) -> ttk.Menubutton:
        button = ttk.Menubutton(parent, text=self.t("menu_button"))
        menu = tk.Menu(button, tearoff=False)

        file_menu = tk.Menu(menu, tearoff=False)
        file_menu.add_command(label=self.t("load_image"), command=self.load_image)
        file_menu.add_command(label=self.t("open_mask_library"), command=self.open_mask_library)
        file_menu.add_command(label=self.t("clear_workspace"), command=self.clear_workspace)

        export_menu = tk.Menu(menu, tearoff=False)
        export_menu.add_command(label=self.t("save_png"), command=self.save_png)
        export_menu.add_command(label=self.t("save_mask"), command=self.save_mask)
        export_menu.add_command(
            label=self.t("save_mask_to_library"),
            command=self.save_mask_to_library,
        )
        export_menu.add_command(
            label=self.t("save_mockup_template"),
            command=self.save_mockup_template,
        )

        send_menu = tk.Menu(menu, tearoff=False)
        send_menu.add_command(
            label=self.t("send_to_background"),
            command=lambda: self.send_to_module("background"),
        )
        send_menu.add_command(
            label=self.t("send_to_mockups"),
            command=lambda: self.send_to_module("mockups"),
        )

        view_menu = tk.Menu(menu, tearoff=False)
        view_menu.add_command(label="100%", command=self.zoom_actual)
        view_menu.add_command(label=self.t("fit_view"), command=self.zoom_fit)
        view_menu.add_command(label=self.t("normal_window"), command=self.toggle_window_size)

        menu.add_cascade(label=self.t("menu_file"), menu=file_menu)
        menu.add_cascade(label=self.t("menu_export"), menu=export_menu)
        menu.add_cascade(label=self.t("menu_send_to"), menu=send_menu)
        menu.add_cascade(label=self.t("menu_view"), menu=view_menu)
        button.configure(menu=menu)
        return button

    def _legend_row(self, parent: ttk.Frame, color: str, text: str) -> None:
        row = ttk.Frame(parent)
        row.pack(fill=tk.X, pady=(4, 0))
        sample = tk.Canvas(row, width=18, height=18, highlightthickness=1, highlightbackground="#999")
        sample.create_rectangle(0, 0, 18, 18, fill=color, outline=color)
        sample.pack(side=tk.LEFT)
        ttk.Label(row, text=text).pack(side=tk.LEFT, padx=(8, 0))

    def _mask_color_row(self, parent: ttk.Frame) -> None:
        row = ttk.Frame(parent)
        row.pack(fill=tk.X, pady=(4, 8))
        self.remove_color_sample = tk.Canvas(
            row,
            width=18,
            height=18,
            highlightthickness=1,
            highlightbackground="#999",
        )
        self.remove_color_rect = self.remove_color_sample.create_rectangle(
            0,
            0,
            18,
            18,
            fill=self.remove_overlay_color,
            outline=self.remove_overlay_color,
        )
        self.remove_color_sample.pack(side=tk.LEFT)
        ttk.Label(row, text=self.t("remove_mask_area")).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(
            row,
            text=self.t("choose_mask_color"),
            command=self.choose_mask_color,
        ).pack(side=tk.RIGHT)

    def _protect_color_row(self, parent: ttk.Frame) -> None:
        row = ttk.Frame(parent)
        row.pack(fill=tk.X, pady=(4, 0))
        self.protect_color_sample = tk.Canvas(
            row,
            width=18,
            height=18,
            highlightthickness=1,
            highlightbackground="#999",
        )
        self.protect_color_rect = self.protect_color_sample.create_rectangle(
            0,
            0,
            18,
            18,
            fill=self.protect_overlay_color,
            outline=self.protect_overlay_color,
        )
        self.protect_color_sample.pack(side=tk.LEFT)
        ttk.Label(row, text=self.t("protect_mask_area")).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(
            row,
            text=self.t("choose_protect_color"),
            command=self.choose_protect_color,
        ).pack(side=tk.RIGHT)

    def _add_scale(
        self,
        parent: ttk.Frame,
        key: str,
        variable: tk.IntVar,
        start: int,
        end: int,
        command: Optional[Callable[[str], None]] = None,
        value_text: Optional[tk.StringVar] = None,
    ) -> None:
        row = ttk.Frame(parent)
        row.pack(fill=tk.X, pady=(0, 10))
        label_row = ttk.Frame(row)
        label_row.pack(fill=tk.X)
        ttk.Label(label_row, text=self.t(key)).pack(side=tk.LEFT)
        ttk.Label(label_row, textvariable=value_text or variable).pack(side=tk.RIGHT)
        ttk.Scale(
            row,
            from_=start,
            to=end,
            variable=variable,
            orient=tk.HORIZONTAL,
            command=command,
        ).pack(fill=tk.X)

    def choose_mask_color(self) -> None:
        _rgb, color = colorchooser.askcolor(
            color=self.remove_overlay_color,
            title=self.t("choose_mask_color"),
            parent=self,
        )
        if not color:
            return
        self.remove_overlay_color = color
        self.update_mask_color_sample()
        self.request_render_preview()

    def choose_protect_color(self) -> None:
        _rgb, color = colorchooser.askcolor(
            color=self.protect_overlay_color,
            title=self.t("choose_protect_color"),
            parent=self,
        )
        if not color:
            return
        self.protect_overlay_color = color
        self.update_protect_color_sample()
        self.request_render_preview()

    def update_mask_color_sample(self) -> None:
        if not hasattr(self, "remove_color_sample"):
            return
        self.remove_color_sample.itemconfigure(
            self.remove_color_rect,
            fill=self.remove_overlay_color,
            outline=self.remove_overlay_color,
        )

    def update_protect_color_sample(self) -> None:
        if not hasattr(self, "protect_color_sample"):
            return
        self.protect_color_sample.itemconfigure(
            self.protect_color_rect,
            fill=self.protect_overlay_color,
            outline=self.protect_overlay_color,
        )

    def update_mask_overlay_opacity(self) -> None:
        self.mask_overlay_opacity_text.set(f"{int(self.mask_overlay_opacity.get())}%")
        self.request_render_preview()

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
        self.load_image_path(Path(path))

    def load_image_path(self, path: Path) -> None:
        try:
            self.source_image = Image.open(path).convert("RGBA")
        except Exception as exc:
            messagebox.showerror(self.t("app_name"), f"{self.t('image_open_failed')}\n{exc}")
            return
        self.remove_mask = Image.new("L", self.source_image.size, 0)
        self.protect_mask = Image.new("L", self.source_image.size, 0)
        self.edge_map = self.build_edge_map(self.source_image)
        self.preview_source_cache = None
        self.preview_source_cache_key = None
        self.undo_stack.clear()
        self.update_undo_button()
        self.current_path = path
        self.fit_to_window = True
        self.update_zoom_text()
        self.status.set(f"{self.t('loaded_image')}: {self.current_path.name}")
        self.render_preview()

    def clear_workspace(self) -> None:
        if self.render_after_id is not None:
            try:
                self.after_cancel(self.render_after_id)
            except tk.TclError:
                pass
            self.render_after_id = None
        self.source_image = None
        self.remove_mask = None
        self.protect_mask = None
        self.edge_map = None
        self.current_path = None
        self.preview_photo = None
        self.preview_source_cache = None
        self.preview_source_cache_key = None
        self.preview_bounds = (0, 0, 0, 0)
        self.preview_scale = 1.0
        self.render_pending = False
        self.render_after_id = None
        self.undo_stack.clear()
        self.active_stroke_mode = None
        self.pending_stroke_points.clear()
        self.pending_canvas_points.clear()
        self.stroke_start_point = None
        self.stroke_start_canvas_point = None
        self.show_result.set(False)
        self.fit_to_window = True
        self.zoom_scale = 1.0
        self.update_undo_button()
        self.update_zoom_text()
        self.status.set(self.t("workspace_cleared"))
        self.render_preview()

    def save_png(self) -> None:
        if self.source_image is None or self.remove_mask is None:
            messagebox.showinfo(self.t("app_name"), self.t("load_image_to_start"))
            return
        initial = "masked_result.png"
        if self.current_path:
            initial = f"{self.current_path.stem}_masked.png"
        target = filedialog.asksaveasfilename(
            title=self.t("save_png"),
            initialfile=initial,
            defaultextension=".png",
            filetypes=[("PNG", "*.png"), ("All files", "*.*")],
        )
        if not target:
            return
        self.build_result_image().save(target)
        self.status.set(f"{self.t('saved')}: {target}")

    def send_to_module(self, module_id: str) -> None:
        if self.source_image is None or self.remove_mask is None:
            messagebox.showinfo(self.t("app_name"), self.t("load_image_to_start"))
            return
        if self.open_image_callback is None:
            messagebox.showinfo(self.t("app_name"), self.t("send_unavailable"))
            return
        folder = ensure_transfer_dir()
        source_stem = self.current_path.stem if self.current_path else "mask_result"
        if module_id == "mockups":
            asset_dir = unique_folder_path(folder, f"{source_stem}_mockup_transfer")
            asset_dir.mkdir(parents=True, exist_ok=True)
            target = asset_dir / "base.png"
            mask_target = asset_dir / "mask.png"
            protect_target = asset_dir / "protect.png"
            light_map_target = asset_dir / "light-map.png"
            shadow_map_target = asset_dir / "shadow-map.png"
            highlight_map_target = asset_dir / "highlight-map.png"
            self.source_image.save(target)
            self.remove_mask.save(mask_target)
            light_map, shadow_map, highlight_map = self.build_surface_light_maps()
            light_map.save(light_map_target)
            shadow_map.save(shadow_map_target)
            highlight_map.save(highlight_map_target)
            if self.protect_mask is not None:
                self.protect_mask.save(protect_target)
            write_metadata(
                asset_dir / "transfer.json",
                {
                    "kind": "masklab-mockup-transfer",
                    "base": target.name,
                    "mask": mask_target.name,
                    "protect": protect_target.name,
                    "light_map": light_map_target.name,
                    "shadow_map": shadow_map_target.name,
                    "highlight_map": highlight_map_target.name,
                    "source": str(self.current_path) if self.current_path else "",
                    "width": self.remove_mask.width,
                    "height": self.remove_mask.height,
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                },
            )
        else:
            target = unique_png_path(folder, f"{source_stem}_mask")
            self.build_result_image().save(target)
        self.open_image_callback(module_id, target)
        self.status.set(f"{self.t('sent_to_module')}: {target.name}")

    def save_mask(self) -> None:
        if self.remove_mask is None:
            messagebox.showinfo(self.t("app_name"), self.t("load_image_to_start"))
            return
        initial = "mask.png"
        if self.current_path:
            initial = f"{self.current_path.stem}_mask.png"
        target = filedialog.asksaveasfilename(
            title=self.t("save_mask"),
            initialfile=initial,
            defaultextension=".png",
            filetypes=[("PNG", "*.png"), ("All files", "*.*")],
        )
        if not target:
            return
        self.remove_mask.save(target)
        self.status.set(f"{self.t('mask_saved')}: {target}")

    def save_mask_to_library(self) -> None:
        if self.source_image is None or self.remove_mask is None:
            messagebox.showinfo(self.t("app_name"), self.t("load_image_to_start"))
            return
        self.mask_library_dir = ensure_mask_library_dir()
        source_stem = self.current_path.stem if self.current_path else "mask"
        asset_dir = unique_folder_path(self.mask_library_dir, f"{source_stem}_mask")
        asset_dir.mkdir(parents=True, exist_ok=True)
        mask_path = asset_dir / "mask.png"
        preview_path = asset_dir / "preview.png"
        result_path = asset_dir / "result.png"
        self.remove_mask.save(mask_path)
        self.build_library_preview().save(preview_path)
        self.build_result_image().save(result_path)
        write_metadata(
            asset_dir / "metadata.json",
            {
                "kind": "masklab-mask-package",
                "mask": mask_path.name,
                "preview": preview_path.name,
                "result": result_path.name,
                "source": str(self.current_path) if self.current_path else "",
                "width": self.remove_mask.width,
                "height": self.remove_mask.height,
                "created_at": datetime.now().isoformat(timespec="seconds"),
            },
        )
        self.status.set(f"{self.t('mask_saved_to_library')}: {asset_dir}")

    def save_mockup_template(self) -> None:
        if self.source_image is None or self.remove_mask is None:
            messagebox.showinfo(self.t("app_name"), self.t("load_image_to_start"))
            return
        if self.remove_mask.getbbox() is None:
            messagebox.showinfo(self.t("app_name"), self.t("mask_empty"))
            return
        self.mockup_library_dir = ensure_mockup_library_dir()
        source_stem = self.current_path.stem if self.current_path else "surface"
        asset_dir = unique_folder_path(self.mockup_library_dir, f"{source_stem}_mockup")
        asset_dir.mkdir(parents=True, exist_ok=True)
        base_path = asset_dir / "base.png"
        mask_path = asset_dir / "surface-mask.png"
        light_map_path = asset_dir / "light-map.png"
        shadow_map_path = asset_dir / "shadow-map.png"
        highlight_map_path = asset_dir / "highlight-map.png"
        preview_path = asset_dir / "preview.png"
        self.source_image.save(base_path)
        self.remove_mask.save(mask_path)
        light_map, shadow_map, highlight_map = self.build_surface_light_maps()
        light_map.save(light_map_path)
        shadow_map.save(shadow_map_path)
        highlight_map.save(highlight_map_path)
        self.build_mockup_template_preview().save(preview_path)
        write_metadata(
            asset_dir / "project.json",
            {
                "kind": "masklab-mockup-template",
                "base": base_path.name,
                "surface_mask": mask_path.name,
                "light_map": light_map_path.name,
                "shadow_map": shadow_map_path.name,
                "highlight_map": highlight_map_path.name,
                "preview": preview_path.name,
                "source": str(self.current_path) if self.current_path else "",
                "width": self.remove_mask.width,
                "height": self.remove_mask.height,
                "created_at": datetime.now().isoformat(timespec="seconds"),
                "notes": "Surface mask marks the design placement area. Light maps are generated from the original base image.",
            },
        )
        self.status.set(f"{self.t('mockup_template_saved')}: {asset_dir}")

    def open_mask_library(self) -> None:
        self.mask_library_dir = ensure_mask_library_dir()
        try:
            import os

            os.startfile(str(self.mask_library_dir))
        except Exception as exc:
            messagebox.showerror(self.t("app_name"), f"{self.t('open_failed')}\n{exc}")

    def build_result_image(self) -> Image.Image:
        if self.source_image is None or self.remove_mask is None:
            return Image.new("RGBA", (1, 1), (0, 0, 0, 0))
        result = self.source_image.copy()
        alpha = self.remove_mask.point(lambda value: 255 - value)
        result.putalpha(alpha)
        return result

    def build_surface_light_maps(self) -> tuple[Image.Image, Image.Image, Image.Image]:
        if self.source_image is None or self.remove_mask is None:
            empty = Image.new("L", (1, 1), 128)
            return empty, empty.copy(), empty.copy()
        mask = self.remove_mask
        luminance = ImageOps.grayscale(self.source_image)
        blur_radius = max(1.0, min(self.source_image.size) / 140)
        luminance = luminance.filter(ImageFilter.GaussianBlur(radius=blur_radius))
        luminance = ImageOps.autocontrast(luminance, cutoff=1)
        light_map = Image.new("L", self.source_image.size, 128)
        light_map.paste(luminance, (0, 0), mask)
        shadow_map = light_map.point(
            lambda value: int(max(0, min(255, (128 - value) * 2))) if value < 128 else 0
        )
        highlight_map = light_map.point(
            lambda value: int(max(0, min(255, (value - 128) * 2))) if value > 128 else 0
        )
        return light_map, shadow_map, highlight_map

    def build_mockup_template_preview(self) -> Image.Image:
        if self.source_image is None or self.remove_mask is None:
            return Image.new("RGBA", (1, 1), (0, 0, 0, 0))
        preview = self.source_image.copy().convert("RGBA")
        overlay = Image.new("RGBA", preview.size, (13, 110, 253, 0))
        overlay.putalpha(self.remove_mask.point(lambda value: int(value * 110 / 255)))
        preview.alpha_composite(overlay)
        return preview

    def render_preview(self) -> None:
        self.render_pending = False
        self.render_after_id = None
        x_view = self.canvas.xview()
        y_view = self.canvas.yview()
        self.canvas.delete("all")
        self.preview_bounds = (0, 0, 0, 0)
        width = max(self.canvas.winfo_width(), 1)
        height = max(self.canvas.winfo_height(), 1)
        image = self.current_display_image(width - 24, height - 24)
        if image is None:
            self.canvas.configure(scrollregion=(0, 0, width, height))
            self.canvas.create_text(
                width / 2,
                height / 2,
                text=self.t("module_drop_hint"),
                fill="#68707a",
                font=("Segoe UI", 16),
                width=max(width - 120, 240),
            )
            return
        checker = self._checkerboard(image.size)
        checker.alpha_composite(image)
        self.preview_photo = ImageTk.PhotoImage(checker)
        x = 12 if checker.width > width - 24 else max(12, (width - checker.width) // 2)
        y = 12 if checker.height > height - 24 else max(12, (height - checker.height) // 2)
        self.preview_bounds = (x, y, checker.width, checker.height)
        self.canvas.configure(
            scrollregion=(0, 0, max(width, checker.width + 24), max(height, checker.height + 24))
        )
        self.canvas.create_image(x, y, anchor=tk.NW, image=self.preview_photo)
        if checker.width > width or checker.height > height:
            self.canvas.xview_moveto(x_view[0])
            self.canvas.yview_moveto(y_view[0])

    def request_render_preview(self) -> None:
        if self.render_pending:
            return
        self.render_pending = True
        self.render_after_id = self.after(35, self.render_preview)

    def current_display_image(self, max_width: int, max_height: int) -> Optional[Image.Image]:
        if self.source_image is None:
            return None
        display_size = self.display_size(max_width, max_height)
        base = self.cached_source_preview(display_size)
        if self.show_result.get():
            if self.remove_mask is None:
                return base
            mask = self.remove_mask.resize(display_size, Image.Resampling.LANCZOS)
            base.putalpha(mask.point(lambda value: 255 - value))
            return base
        if self.remove_mask is None or self.protect_mask is None:
            return base
        remove_overlay = Image.new("RGBA", display_size, (*self.remove_overlay_rgb(), 0))
        remove_mask = self.remove_mask.resize(display_size, Image.Resampling.LANCZOS)
        remove_overlay.putalpha(remove_mask.point(self.mask_overlay_alpha))
        protect_overlay = Image.new("RGBA", display_size, (*self.protect_overlay_rgb(), 0))
        protect_mask = self.protect_mask.resize(display_size, Image.Resampling.LANCZOS)
        protect_overlay.putalpha(protect_mask.point(self.mask_overlay_alpha))
        base.alpha_composite(remove_overlay)
        base.alpha_composite(protect_overlay)
        return base

    def build_overlay_image(self) -> Image.Image:
        if self.source_image is None:
            return Image.new("RGBA", (1, 1), (0, 0, 0, 0))
        base = self.source_image.convert("RGBA")
        if self.remove_mask is None or self.protect_mask is None:
            return base
        remove_overlay = Image.new("RGBA", base.size, (*self.remove_overlay_rgb(), 0))
        remove_overlay.putalpha(self.remove_mask.point(self.mask_overlay_alpha))
        protect_overlay = Image.new("RGBA", base.size, (*self.protect_overlay_rgb(), 0))
        protect_overlay.putalpha(self.protect_mask.point(self.mask_overlay_alpha))
        base.alpha_composite(remove_overlay)
        base.alpha_composite(protect_overlay)
        return base

    def build_library_preview(self) -> Image.Image:
        if self.source_image is None:
            return Image.new("RGBA", (1, 1), (0, 0, 0, 0))
        max_side = 1400
        scale = min(max_side / self.source_image.width, max_side / self.source_image.height, 1.0)
        size = (
            max(1, int(self.source_image.width * scale)),
            max(1, int(self.source_image.height * scale)),
        )
        preview = self.source_image.resize(size, Image.Resampling.LANCZOS).convert("RGBA")
        if self.remove_mask is None or self.protect_mask is None:
            return preview
        remove_overlay = Image.new("RGBA", size, (*self.remove_overlay_rgb(), 0))
        remove_mask = self.remove_mask.resize(size, Image.Resampling.LANCZOS)
        remove_overlay.putalpha(remove_mask.point(self.mask_overlay_alpha))
        protect_overlay = Image.new("RGBA", size, (*self.protect_overlay_rgb(), 0))
        protect_mask = self.protect_mask.resize(size, Image.Resampling.LANCZOS)
        protect_overlay.putalpha(protect_mask.point(self.mask_overlay_alpha))
        preview.alpha_composite(remove_overlay)
        preview.alpha_composite(protect_overlay)
        return preview

    def remove_overlay_rgb(self) -> tuple[int, int, int]:
        color = self.remove_overlay_color.strip().lstrip("#")
        if len(color) != 6:
            return (229, 57, 53)
        try:
            return (int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16))
        except ValueError:
            return (229, 57, 53)

    def protect_overlay_rgb(self) -> tuple[int, int, int]:
        color = self.protect_overlay_color.strip().lstrip("#")
        if len(color) != 6:
            return (24, 165, 88)
        try:
            return (int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16))
        except ValueError:
            return (24, 165, 88)

    def mask_overlay_alpha(self, value: int) -> int:
        return int(value * max(0, min(100, self.mask_overlay_opacity.get())) / 100)

    def begin_selected_stroke(self, event: tk.Event) -> None:
        self.begin_stroke(event, self.manual_mode.get())

    def begin_restore_stroke(self, event: tk.Event) -> None:
        self.begin_stroke(event, "restore")

    def begin_stroke(self, event: tk.Event, mode: str) -> None:
        if self.source_image is None or self.remove_mask is None or self.protect_mask is None:
            return
        point = self.preview_to_image(int(event.x), int(event.y))
        if point is None:
            return
        if mode == "smart_remove":
            self.active_stroke_mode = None
            self.pending_stroke_points.clear()
            self.pending_canvas_points.clear()
            self.push_undo_box(self.full_mask_box())
            self.apply_brush(point[0], point[1], mode)
            self.render_preview()
            self.status.set(self.t("mask_updated"))
            return
        self.active_stroke_mode = mode
        self.stroke_start_point = point
        self.stroke_start_canvas_point = (
            int(self.canvas.canvasx(event.x)),
            int(self.canvas.canvasy(event.y)),
        )
        self.pending_stroke_points = [point]
        self.pending_canvas_points = [self.stroke_start_canvas_point]
        self.canvas.delete("stroke_preview")
        self.draw_pending_stroke_preview(mode)
        self.status.set(self.t("mask_updated"))

    def continue_stroke(self, event: tk.Event) -> None:
        if not self.active_stroke_mode:
            return
        point = self.preview_to_image(int(event.x), int(event.y))
        if point is None:
            return
        if self.pending_stroke_points and point == self.pending_stroke_points[-1]:
            return
        canvas_point = (int(self.canvas.canvasx(event.x)), int(self.canvas.canvasy(event.y)))
        if event.state & 0x0001 and self.stroke_start_point and self.stroke_start_canvas_point:
            self.pending_stroke_points = [self.stroke_start_point, point]
            self.pending_canvas_points = [self.stroke_start_canvas_point, canvas_point]
        else:
            self.pending_stroke_points.append(point)
            self.pending_canvas_points.append(canvas_point)
        self.draw_pending_stroke_preview(self.active_stroke_mode)
        self.status.set(self.t("mask_updated"))

    def end_stroke(self, _event: tk.Event) -> None:
        mode = self.active_stroke_mode
        points = self.pending_stroke_points[:]
        self.active_stroke_mode = None
        self.pending_stroke_points = []
        self.pending_canvas_points = []
        self.stroke_start_point = None
        self.stroke_start_canvas_point = None
        if not mode or not points:
            self.canvas.delete("stroke_preview")
            return
        self.status.set(self.t("mask_applying"))
        self.after(1, lambda value=mode, stroke=points: self.apply_pending_stroke(value, stroke))

    def draw_pending_stroke_preview(self, mode: str) -> None:
        self.canvas.delete("stroke_preview")
        if not self.pending_canvas_points:
            return
        radius = max(2, int(self.brush_size.get() * self.preview_scale / 2))
        if mode == "protect":
            color = self.protect_overlay_color
        elif mode == "restore":
            color = "#0d6efd"
        else:
            color = self.remove_overlay_color
        if len(self.pending_canvas_points) == 1:
            x, y = self.pending_canvas_points[0]
            self.canvas.create_oval(
                x - radius,
                y - radius,
                x + radius,
                y + radius,
                outline=color,
                width=2,
                tags="stroke_preview",
            )
            return
        flat_points: list[int] = []
        for x, y in self.pending_canvas_points:
            flat_points.extend((x, y))
        self.canvas.create_line(
            *flat_points,
            fill=color,
            width=max(2, radius * 2),
            capstyle=tk.ROUND,
            joinstyle=tk.ROUND,
            stipple="gray50",
            tags="stroke_preview",
        )

    def apply_pending_stroke(self, mode: str, points: list[tuple[int, int]]) -> None:
        simplified_points = self.simplify_stroke_points(points)
        if not simplified_points:
            self.canvas.delete("stroke_preview")
            self.status.set(self.t("mask_updated"))
            return
        radius = max(1, int(self.brush_size.get()) // 2)
        undo_points = self.interpolate_stroke_points(simplified_points)
        undo_box = self.stroke_bounds(undo_points or simplified_points, pad=max(8, radius * 3))
        if undo_box is not None:
            self.push_undo_box(undo_box)

        can_draw_directly = mode in {"protect", "restore"} or (
            mode == "remove" and (not self.edge_snap.get() or self.edge_map is None)
        )
        if can_draw_directly:
            self.apply_direct_stroke(mode, simplified_points)
            if mode == "remove":
                self.refine_manual_stroke_region(undo_points or simplified_points)
        else:
            stroke_points = undo_points
            for x, y in stroke_points:
                self.apply_brush(x, y, mode)
            if mode == "remove" and stroke_points:
                self.refine_manual_stroke_region(stroke_points)
        self.canvas.delete("stroke_preview")
        self.render_preview()
        self.status.set(self.t("mask_updated"))

    def apply_direct_stroke(self, mode: str, points: list[tuple[int, int]]) -> None:
        if self.remove_mask is None or self.protect_mask is None or not points:
            return
        radius = max(1, int(self.brush_size.get()) // 2)
        box = self.stroke_bounds(points, pad=radius + 2)
        if box is None:
            return
        left, top, right, bottom = box
        width = right - left
        height = bottom - top
        if width <= 0 or height <= 0:
            return
        local_points = [(x - left, y - top) for x, y in points]
        stroke_mask = Image.new("L", (width, height), 0)
        draw = ImageDraw.Draw(stroke_mask)
        brush_width = max(2, int(self.brush_size.get()))
        if len(local_points) == 1:
            x, y = local_points[0]
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=255)
        else:
            draw.line(local_points, fill=255, width=brush_width, joint="curve")
            for x, y in (local_points[0], local_points[-1]):
                draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=255)

        remove_crop = self.remove_mask.crop(box)
        protect_crop = self.protect_mask.crop(box)
        if mode == "protect":
            protect_crop.paste(255, mask=stroke_mask)
            remove_crop.paste(0, mask=stroke_mask)
        elif mode == "restore":
            remove_crop.paste(0, mask=stroke_mask)
            protect_crop.paste(0, mask=stroke_mask)
        else:
            drawable_mask = ImageChops.subtract(stroke_mask, protect_crop)
            remove_crop.paste(255, mask=drawable_mask)
        self.remove_mask.paste(remove_crop, box)
        self.protect_mask.paste(protect_crop, box)

    def stroke_bounds(
        self, points: list[tuple[int, int]], pad: int = 0
    ) -> Optional[tuple[int, int, int, int]]:
        if self.remove_mask is None or not points:
            return None
        width, height = self.remove_mask.size
        left = max(0, min(x for x, _y in points) - pad)
        top = max(0, min(y for _x, y in points) - pad)
        right = min(width, max(x for x, _y in points) + pad + 1)
        bottom = min(height, max(y for _x, y in points) + pad + 1)
        if right <= left or bottom <= top:
            return None
        return (left, top, right, bottom)

    def simplify_stroke_points(self, points: list[tuple[int, int]]) -> list[tuple[int, int]]:
        if len(points) <= 2:
            return points
        radius = max(1, int(self.brush_size.get()) // 2)
        min_distance_sq = max(1, int(radius * 0.35) ** 2)
        simplified = [points[0]]
        last_x, last_y = points[0]
        for x, y in points[1:-1]:
            if (x - last_x) * (x - last_x) + (y - last_y) * (y - last_y) < min_distance_sq:
                continue
            simplified.append((x, y))
            last_x, last_y = x, y
        if simplified[-1] != points[-1]:
            simplified.append(points[-1])
        return simplified

    def interpolate_stroke_points(self, points: list[tuple[int, int]]) -> list[tuple[int, int]]:
        if len(points) <= 1:
            return points
        radius = max(1, int(self.brush_size.get()) // 2)
        step = max(1, int(radius * 0.45))
        result: list[tuple[int, int]] = []
        for first, second in zip(points, points[1:]):
            x1, y1 = first
            x2, y2 = second
            dx = x2 - x1
            dy = y2 - y1
            distance = max(abs(dx), abs(dy))
            count = max(1, distance // step)
            for index in range(count + 1):
                x = int(round(x1 + dx * index / count))
                y = int(round(y1 + dy * index / count))
                if not result or result[-1] != (x, y):
                    result.append((x, y))
        return result

    def preview_to_image(self, canvas_x: int, canvas_y: int) -> Optional[tuple[int, int]]:
        image = self.source_image
        if image is None:
            return None
        canvas_x = int(self.canvas.canvasx(canvas_x))
        canvas_y = int(self.canvas.canvasy(canvas_y))
        x, y, width, height = self.preview_bounds
        if width <= 0 or height <= 0:
            return None
        local_x = canvas_x - x
        local_y = canvas_y - y
        if local_x < 0 or local_y < 0 or local_x >= width or local_y >= height:
            return None
        image_x = int(local_x * image.width / width)
        image_y = int(local_y * image.height / height)
        return (
            max(0, min(image.width - 1, image_x)),
            max(0, min(image.height - 1, image_y)),
        )

    def apply_brush(self, center_x: int, center_y: int, mode: str) -> None:
        if self.remove_mask is None or self.protect_mask is None:
            return
        radius = max(1, int(self.brush_size.get()) // 2)
        radius_sq = radius * radius
        left = max(0, center_x - radius)
        right = min(self.remove_mask.width - 1, center_x + radius)
        top = max(0, center_y - radius)
        bottom = min(self.remove_mask.height - 1, center_y + radius)
        remove_pixels = self.remove_mask.load()
        protect_pixels = self.protect_mask.load()
        edge_limit = max(20, 220 - int(self.edge_sensitivity.get()))
        if mode == "smart_remove":
            self.apply_smart_remove(center_x, center_y, edge_limit)
            return
        if mode == "remove" and self.edge_snap.get() and self.edge_map is not None:
            self.apply_edge_snapped_remove(center_x, center_y, radius, edge_limit)
            return
        for y in range(top, bottom + 1):
            dy_sq = (y - center_y) * (y - center_y)
            for x in range(left, right + 1):
                if (x - center_x) * (x - center_x) + dy_sq > radius_sq:
                    continue
                if mode == "protect":
                    protect_pixels[x, y] = 255
                    remove_pixels[x, y] = 0
                elif mode == "restore":
                    remove_pixels[x, y] = 0
                    protect_pixels[x, y] = 0
                else:
                    if protect_pixels[x, y] == 0:
                        remove_pixels[x, y] = 255

    def apply_smart_remove(self, start_x: int, start_y: int, edge_limit: int) -> None:
        if self.source_image is None or self.remove_mask is None or self.protect_mask is None:
            return
        source = self.source_image
        width, height = source.size
        source_pixels = source.load()
        remove_pixels = self.remove_mask.load()
        protect_pixels = self.protect_mask.load()
        edge_pixels = self.edge_map.load() if self.edge_map is not None else None
        target = source_pixels[start_x, start_y][:3]
        tolerance = max(1, int(self.smart_tolerance.get()))
        tolerance_sq = int(tolerance * 1.35) ** 2
        broad_tolerance_sq = int(tolerance * 2.35) ** 2
        local_tolerance_sq = int(max(20, tolerance * 0.85)) ** 2
        visited = bytearray(width * height)
        queue: deque[tuple[int, int, tuple[int, int, int]]] = deque([(start_x, start_y, target)])
        changed = False
        min_x = max_x = start_x
        min_y = max_y = start_y

        while queue:
            x, y, previous_color = queue.popleft()
            if x < 0 or y < 0 or x >= width or y >= height:
                continue
            index = y * width + x
            if visited[index]:
                continue
            visited[index] = 1
            if protect_pixels[x, y] != 0:
                continue
            if (
                self.edge_snap.get()
                and edge_pixels is not None
                and (x != start_x or y != start_y)
                and edge_pixels[x, y] >= edge_limit
            ):
                continue
            color = source_pixels[x, y][:3]
            target_distance = self.color_distance_sq(color, target)
            local_distance = self.color_distance_sq(color, previous_color)
            if target_distance > tolerance_sq and (
                target_distance > broad_tolerance_sq or local_distance > local_tolerance_sq
            ):
                continue
            remove_pixels[x, y] = 255
            changed = True
            min_x = min(min_x, x)
            min_y = min(min_y, y)
            max_x = max(max_x, x)
            max_y = max(max_y, y)
            queue.append((x + 1, y, color))
            queue.append((x - 1, y, color))
            queue.append((x, y + 1, color))
            queue.append((x, y - 1, color))
            queue.append((x + 1, y + 1, color))
            queue.append((x - 1, y - 1, color))
            queue.append((x + 1, y - 1, color))
            queue.append((x - 1, y + 1, color))
        if changed:
            self.refine_smart_mask_region(min_x, min_y, max_x, max_y)

    def refine_smart_mask_region(self, left: int, top: int, right: int, bottom: int) -> None:
        if self.remove_mask is None or self.protect_mask is None:
            return
        pad = max(4, int(self.brush_size.get()) // 3)
        box = (
            max(0, left - pad),
            max(0, top - pad),
            min(self.remove_mask.width, right + pad + 1),
            min(self.remove_mask.height, bottom + pad + 1),
        )
        crop = self.remove_mask.crop(box)
        protect_crop = self.protect_mask.crop(box)
        crop = crop.filter(ImageFilter.MaxFilter(5))
        crop = crop.filter(ImageFilter.ModeFilter(3))
        crop = crop.filter(ImageFilter.GaussianBlur(radius=0.9))
        crop = crop.point(lambda value: 255 if value > 86 else 0)
        crop = self.fill_closed_mask_holes(crop, protect_crop)
        crop = crop.filter(ImageFilter.GaussianBlur(radius=0.7))
        crop_pixels = crop.load()
        protect_pixels = protect_crop.load()
        for y in range(crop.height):
            for x in range(crop.width):
                if protect_pixels[x, y]:
                    crop_pixels[x, y] = 0
                elif crop_pixels[x, y] > 190:
                    crop_pixels[x, y] = 255
                elif crop_pixels[x, y] < 24:
                    crop_pixels[x, y] = 0
        self.remove_mask.paste(crop, box)

    def fill_closed_mask_holes(self, mask: Image.Image, protect_mask: Image.Image) -> Image.Image:
        width, height = mask.size
        if width <= 2 or height <= 2:
            return mask
        mask_pixels = mask.load()
        protect_pixels = protect_mask.load()
        outside = bytearray(width * height)
        queue: deque[tuple[int, int]] = deque()

        def add_outside_seed(x: int, y: int) -> None:
            index = y * width + x
            if outside[index] or mask_pixels[x, y] >= 128 or protect_pixels[x, y] != 0:
                return
            outside[index] = 1
            queue.append((x, y))

        for x in range(width):
            add_outside_seed(x, 0)
            add_outside_seed(x, height - 1)
        for y in range(height):
            add_outside_seed(0, y)
            add_outside_seed(width - 1, y)

        while queue:
            x, y = queue.popleft()
            for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if nx < 0 or ny < 0 or nx >= width or ny >= height:
                    continue
                index = ny * width + nx
                if outside[index] or mask_pixels[nx, ny] >= 128 or protect_pixels[nx, ny] != 0:
                    continue
                outside[index] = 1
                queue.append((nx, ny))

        result = mask.copy()
        result_pixels = result.load()
        for y in range(height):
            for x in range(width):
                if protect_pixels[x, y] != 0:
                    result_pixels[x, y] = 0
                elif result_pixels[x, y] < 128 and not outside[y * width + x]:
                    result_pixels[x, y] = 255
        return result

    def refine_manual_stroke_region(self, points: list[tuple[int, int]]) -> None:
        if self.remove_mask is None or self.protect_mask is None or not points:
            return
        radius = max(1, int(self.brush_size.get()) // 2)
        pad = max(4, int(radius * 1.2))
        left = max(0, min(x for x, _y in points) - pad)
        top = max(0, min(y for _x, y in points) - pad)
        right = min(self.remove_mask.width, max(x for x, _y in points) + pad + 1)
        bottom = min(self.remove_mask.height, max(y for _x, y in points) + pad + 1)
        if right <= left or bottom <= top:
            return

        box = (left, top, right, bottom)
        crop = self.remove_mask.crop(box)
        protect_crop = self.protect_mask.crop(box)
        crop = crop.filter(ImageFilter.MaxFilter(3))
        crop = crop.filter(ImageFilter.ModeFilter(3))
        crop = crop.filter(ImageFilter.GaussianBlur(radius=0.75))
        crop_pixels = crop.load()
        protect_pixels = protect_crop.load()
        for y in range(crop.height):
            for x in range(crop.width):
                if protect_pixels[x, y]:
                    crop_pixels[x, y] = 0
                elif crop_pixels[x, y] > 216:
                    crop_pixels[x, y] = 255
                elif crop_pixels[x, y] < 18:
                    crop_pixels[x, y] = 0
        self.remove_mask.paste(crop, box)

    def apply_edge_snapped_remove(
        self, center_x: int, center_y: int, radius: int, edge_limit: int
    ) -> None:
        if self.remove_mask is None or self.protect_mask is None or self.edge_map is None:
            return
        width, height = self.remove_mask.size
        radius_sq = radius * radius
        left = max(0, center_x - radius)
        right = min(width - 1, center_x + radius)
        top = max(0, center_y - radius)
        bottom = min(height - 1, center_y + radius)
        remove_pixels = self.remove_mask.load()
        protect_pixels = self.protect_mask.load()
        edge_pixels = self.edge_map.load()

        def can_fill(px: int, py: int) -> bool:
            if px < left or px > right or py < top or py > bottom:
                return False
            if (px - center_x) * (px - center_x) + (py - center_y) * (py - center_y) > radius_sq:
                return False
            return protect_pixels[px, py] == 0 and edge_pixels[px, py] < edge_limit

        start: Optional[tuple[int, int]] = None
        if can_fill(center_x, center_y):
            start = (center_x, center_y)
        else:
            search_radius = min(radius, 8)
            best_distance = radius_sq + 1
            for dy in range(-search_radius, search_radius + 1):
                for dx in range(-search_radius, search_radius + 1):
                    px = center_x + dx
                    py = center_y + dy
                    distance = dx * dx + dy * dy
                    if distance < best_distance and can_fill(px, py):
                        start = (px, py)
                        best_distance = distance
        if start is None:
            return

        box_width = right - left + 1
        visited = bytearray(box_width * (bottom - top + 1))
        stack = [start]
        while stack:
            x, y = stack.pop()
            if x < left or x > right or y < top or y > bottom:
                continue
            visited_index = (y - top) * box_width + (x - left)
            if visited[visited_index] or not can_fill(x, y):
                continue
            visited[visited_index] = 1
            remove_pixels[x, y] = 255
            stack.append((x + 1, y))
            stack.append((x - 1, y))
            stack.append((x, y + 1))
            stack.append((x, y - 1))

    def full_mask_box(self) -> tuple[int, int, int, int]:
        if self.remove_mask is None:
            return (0, 0, 1, 1)
        return (0, 0, self.remove_mask.width, self.remove_mask.height)

    def push_undo(self) -> None:
        self.push_undo_box(self.full_mask_box())

    def push_undo_box(self, box: tuple[int, int, int, int]) -> None:
        if self.remove_mask is None or self.protect_mask is None:
            return
        left, top, right, bottom = box
        left = max(0, min(self.remove_mask.width, left))
        right = max(0, min(self.remove_mask.width, right))
        top = max(0, min(self.remove_mask.height, top))
        bottom = max(0, min(self.remove_mask.height, bottom))
        if right <= left or bottom <= top:
            return
        normalized_box = (left, top, right, bottom)
        self.undo_stack.append(
            (
                normalized_box,
                self.remove_mask.crop(normalized_box),
                self.protect_mask.crop(normalized_box),
            )
        )
        if len(self.undo_stack) > self.max_undo:
            self.undo_stack.pop(0)
        self.update_undo_button()

    def undo_last(self) -> None:
        if not self.undo_stack:
            return
        if self.remove_mask is None or self.protect_mask is None:
            return
        box, remove_crop, protect_crop = self.undo_stack.pop()
        self.remove_mask.paste(remove_crop, box)
        self.protect_mask.paste(protect_crop, box)
        self.update_undo_button()
        self.render_preview()
        self.status.set(self.t("undo_applied"))

    def update_undo_button(self) -> None:
        if hasattr(self, "undo_button"):
            self.undo_button.configure(state=tk.NORMAL if self.undo_stack else tk.DISABLED)

    def display_size(self, max_width: int, max_height: int) -> tuple[int, int]:
        if self.source_image is None:
            return (1, 1)
        if self.fit_to_window:
            scale = min(max_width / self.source_image.width, max_height / self.source_image.height)
            scale = max(0.02, scale)
        else:
            scale = self.zoom_scale
        display_width = max(1, int(round(self.source_image.width * scale)))
        display_height = max(1, int(round(self.source_image.height * scale)))
        max_display_side = 12000
        if display_width > max_display_side or display_height > max_display_side:
            limit = min(max_display_side / display_width, max_display_side / display_height)
            display_width = max(1, int(display_width * limit))
            display_height = max(1, int(display_height * limit))
            scale *= limit
        self.preview_scale = scale
        self.update_zoom_text()
        return (display_width, display_height)

    def cached_source_preview(self, display_size: tuple[int, int]) -> Image.Image:
        if self.source_image is None:
            return Image.new("RGBA", display_size, (0, 0, 0, 0))
        if self.preview_source_cache_key == display_size and self.preview_source_cache is not None:
            return self.preview_source_cache.copy()
        self.preview_source_cache_key = display_size
        self.preview_source_cache = self.source_image.resize(
            display_size, Image.Resampling.LANCZOS
        ).convert("RGBA")
        return self.preview_source_cache.copy()

    def build_edge_map(self, image: Image.Image) -> Image.Image:
        gray = ImageOps.grayscale(image)
        gray = gray.filter(ImageFilter.GaussianBlur(radius=0.7))
        edge = gray.filter(ImageFilter.FIND_EDGES)
        return edge.filter(ImageFilter.GaussianBlur(radius=0.35))

    def color_distance_sq(
        self, first: tuple[int, int, int], second: tuple[int, int, int]
    ) -> int:
        return (
            (int(first[0]) - int(second[0])) ** 2
            + (int(first[1]) - int(second[1])) ** 2
            + (int(first[2]) - int(second[2])) ** 2
        )

    def _checkerboard(self, size: tuple[int, int]) -> Image.Image:
        width, height = size
        tile = 16
        result = Image.new("RGBA", size, "#ffffff")
        draw = ImageDraw.Draw(result)
        for y in range(0, height, tile):
            for x in range(0, width, tile):
                if (x // tile + y // tile) % 2:
                    draw.rectangle((x, y, x + tile - 1, y + tile - 1), fill="#d9dde2")
        return result

    def zoom_in(self) -> None:
        if self.fit_to_window:
            self.zoom_scale = self.preview_scale
        self.fit_to_window = False
        self.zoom_scale = min(8.0, max(0.02, self.zoom_scale * 1.25))
        self.render_preview()

    def zoom_out(self) -> None:
        if self.fit_to_window:
            self.zoom_scale = self.preview_scale
        self.fit_to_window = False
        self.zoom_scale = max(0.02, self.zoom_scale / 1.25)
        self.render_preview()

    def zoom_actual(self) -> None:
        self.fit_to_window = False
        self.zoom_scale = 1.0
        self.render_preview()

    def zoom_fit(self) -> None:
        self.fit_to_window = True
        self.render_preview()

    def update_zoom_text(self) -> None:
        if self.fit_to_window:
            self.zoom_text.set(self.t("fit_view"))
        else:
            self.zoom_text.set(f"{int(round(self.zoom_scale * 100))}%")

    def on_mouse_wheel(self, event: tk.Event) -> None:
        if event.state & 0x0004:
            if event.delta > 0:
                self.zoom_in()
            else:
                self.zoom_out()
            return
        if event.state & 0x0001:
            self.canvas.xview_scroll(-1 * int(event.delta / 120), "units")
        else:
            self.canvas.yview_scroll(-1 * int(event.delta / 120), "units")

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
