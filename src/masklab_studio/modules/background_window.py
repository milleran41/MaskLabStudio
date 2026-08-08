from __future__ import annotations

import io
import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk
from typing import Callable, Optional

from PIL import Image, ImageDraw, ImageTk

from ..background_engine import remove_background, rembg_available
from ..project_store import ensure_transfer_dir, safe_file_stem, unique_png_path
from ..window_state import is_maximized, maximize_window, open_over_parent, restore_window


EXPORT_PRESETS = [
    ("preset_icons", "Icon 16 x 16", 16, 16, True),
    ("preset_icons", "Icon 32 x 32", 32, 32, True),
    ("preset_icons", "Icon 48 x 48", 48, 48, True),
    ("preset_icons", "Icon 128 x 128", 128, 128, True),
    ("preset_icons", "Icon 256 x 256", 256, 256, True),
    ("preset_icons", "Icon 512 x 512", 512, 512, True),
    ("preset_store", "Store Logo 300 x 300", 300, 300, False),
    ("preset_store", "Store Logo 620 x 300", 620, 300, False),
    ("preset_store", "Store Logo 1240 x 600", 1240, 600, False),
    ("preset_youtube", "YouTube Thumbnail 1280 x 720", 1280, 720, False),
    ("preset_youtube", "YouTube Avatar 800 x 800", 800, 800, False),
    ("preset_youtube", "YouTube Community 1080 x 1080", 1080, 1080, False),
]


class SizeExportDialog(tk.Toplevel):
    def __init__(
        self,
        parent: tk.Toplevel,
        translate: Callable[[str], str],
        image: Image.Image,
        source_stem: str,
    ) -> None:
        super().__init__(parent)
        self.t = translate
        self.source_image = image.convert("RGBA")
        self.source_stem = safe_file_stem(source_stem, "masklab_export")
        self.selected_sizes: list[tuple[tk.BooleanVar, str, int, int]] = []
        self.output_folder = tk.StringVar(value=str(self.default_export_folder()))
        self.trim_edges = tk.BooleanVar(value=True)
        self.padding_percent = tk.IntVar(value=8)
        self.include_custom = tk.BooleanVar(value=False)
        self.custom_width = tk.IntVar(value=1024)
        self.custom_height = tk.IntVar(value=1024)
        self.limit_file_size = tk.BooleanVar(value=False)
        self.max_file_size_mb = tk.StringVar(value="3")
        self.status = tk.StringVar(value=self.t("select_sizes_hint"))

        self.title(self.t("export_sizes"))
        self.geometry("660x640")
        self.minsize(560, 560)
        self.transient(parent)
        self.grab_set()

        outer = ttk.Frame(self, padding=12)
        outer.pack(fill=tk.BOTH, expand=True)

        ttk.Label(outer, text=self.t("export_sizes"), font=("Segoe UI", 15, "bold")).pack(
            anchor=tk.W
        )
        ttk.Label(
            outer,
            text=self.t("export_sizes_hint"),
            foreground="#56616d",
            wraplength=600,
        ).pack(anchor=tk.W, pady=(4, 10))

        footer = ttk.Frame(outer)
        footer.pack(side=tk.BOTTOM, fill=tk.X, pady=(10, 0))
        ttk.Button(footer, text=self.t("save_selected_sizes"), command=self.save_selected).pack(
            side=tk.LEFT
        )
        ttk.Button(footer, text=self.t("close"), command=self.destroy).pack(side=tk.RIGHT)

        body = ttk.PanedWindow(outer, orient=tk.HORIZONTAL)
        body.pack(fill=tk.BOTH, expand=True)

        sizes_frame = ttk.LabelFrame(body, text=self.t("sizes"), padding=10)
        body.add(sizes_frame, weight=3)
        for category_key, title, width, height, selected in EXPORT_PRESETS:
            variable = tk.BooleanVar(value=selected)
            self.selected_sizes.append((variable, title, width, height))
            ttk.Checkbutton(
                sizes_frame,
                text=f"{self.t(category_key)}: {title}",
                variable=variable,
            ).pack(anchor=tk.W, pady=1)

        size_buttons = ttk.Frame(sizes_frame)
        size_buttons.pack(fill=tk.X, pady=(10, 0))
        ttk.Button(size_buttons, text=self.t("select_all"), command=self.select_all).pack(
            side=tk.LEFT
        )
        ttk.Button(size_buttons, text=self.t("clear_selection"), command=self.clear_selection).pack(
            side=tk.LEFT, padx=(6, 0)
        )

        options = ttk.LabelFrame(body, text=self.t("export_options"), padding=10)
        body.add(options, weight=2)

        ttk.Label(options, text=self.t("output_folder")).pack(anchor=tk.W)
        folder_row = ttk.Frame(options)
        folder_row.pack(fill=tk.X, pady=(4, 10))
        ttk.Entry(folder_row, textvariable=self.output_folder).pack(
            side=tk.LEFT, fill=tk.X, expand=True
        )
        ttk.Button(folder_row, text=self.t("choose_folder"), command=self.choose_folder).pack(
            side=tk.LEFT, padx=(6, 0)
        )

        ttk.Checkbutton(
            options,
            text=self.t("trim_transparent_edges"),
            variable=self.trim_edges,
        ).pack(anchor=tk.W, pady=(0, 8))

        padding_row = ttk.Frame(options)
        padding_row.pack(fill=tk.X, pady=(0, 12))
        ttk.Label(padding_row, text=self.t("padding_percent")).pack(side=tk.LEFT)
        ttk.Spinbox(
            padding_row,
            from_=0,
            to=40,
            width=5,
            textvariable=self.padding_percent,
        ).pack(side=tk.RIGHT)

        custom = ttk.LabelFrame(options, text=self.t("custom_size"), padding=8)
        custom.pack(fill=tk.X, pady=(2, 0))
        ttk.Checkbutton(
            custom,
            text=self.t("include_custom_size"),
            variable=self.include_custom,
        ).pack(anchor=tk.W, pady=(0, 8))
        custom_grid = ttk.Frame(custom)
        custom_grid.pack(fill=tk.X)
        ttk.Label(custom_grid, text=self.t("width_short")).grid(row=0, column=0, sticky=tk.W)
        ttk.Spinbox(custom_grid, from_=1, to=10000, width=8, textvariable=self.custom_width).grid(
            row=0, column=1, padx=(6, 12)
        )
        ttk.Label(custom_grid, text=self.t("height_short")).grid(row=1, column=0, sticky=tk.W)
        ttk.Spinbox(custom_grid, from_=1, to=10000, width=8, textvariable=self.custom_height).grid(
            row=1, column=1, padx=(6, 12), pady=(4, 0)
        )

        file_limit = ttk.LabelFrame(options, text=self.t("file_size_limit"), padding=8)
        file_limit.pack(fill=tk.X, pady=(10, 0))
        ttk.Checkbutton(
            file_limit,
            text=self.t("limit_file_size"),
            variable=self.limit_file_size,
        ).pack(anchor=tk.W, pady=(0, 6))
        limit_row = ttk.Frame(file_limit)
        limit_row.pack(fill=tk.X)
        ttk.Label(limit_row, text=self.t("max_file_size")).pack(side=tk.LEFT)
        ttk.Entry(limit_row, width=7, textvariable=self.max_file_size_mb).pack(
            side=tk.LEFT, padx=(6, 4)
        )
        ttk.Label(limit_row, text=self.t("megabytes_short")).pack(side=tk.LEFT)
        ttk.Label(
            file_limit,
            text=self.t("file_size_limit_hint"),
            wraplength=240,
            foreground="#56616d",
        ).pack(anchor=tk.W, pady=(6, 0))

        ttk.Label(options, textvariable=self.status, wraplength=250, foreground="#56616d").pack(
            anchor=tk.W, pady=(12, 0)
        )

        self.after(80, lambda: self.focus_force())

    def default_export_folder(self) -> Path:
        user_profile = os.environ.get("USERPROFILE")
        if user_profile:
            return Path(user_profile) / "Downloads" / "MaskLabStudio_Exports"
        return Path.home() / "Downloads" / "MaskLabStudio_Exports"

    def select_all(self) -> None:
        for variable, _title, _width, _height in self.selected_sizes:
            variable.set(True)

    def clear_selection(self) -> None:
        for variable, _title, _width, _height in self.selected_sizes:
            variable.set(False)
        self.include_custom.set(False)

    def choose_folder(self) -> None:
        initial_dir = Path(self.output_folder.get() or str(self.default_export_folder()))
        if not initial_dir.exists():
            initial_dir = initial_dir.parent if initial_dir.parent.exists() else Path.home()
        folder = filedialog.askdirectory(
            title=self.t("choose_folder"),
            initialdir=str(initial_dir),
        )
        if folder:
            self.output_folder.set(folder)

    def save_selected(self) -> None:
        targets: list[tuple[str, int, int]] = [
            (title, width, height)
            for variable, title, width, height in self.selected_sizes
            if variable.get()
        ]
        if self.include_custom.get():
            try:
                width = max(1, int(self.custom_width.get()))
                height = max(1, int(self.custom_height.get()))
            except (tk.TclError, ValueError):
                messagebox.showerror(self.t("app_name"), self.t("invalid_custom_size"))
                return
            targets.append((self.t("preset_custom"), width, height))

        if not targets:
            messagebox.showinfo(self.t("app_name"), self.t("export_nothing_selected"))
            return

        max_bytes: Optional[int] = None
        if self.limit_file_size.get():
            try:
                max_mb = float(self.max_file_size_mb.get().replace(",", "."))
            except ValueError:
                messagebox.showerror(self.t("app_name"), self.t("invalid_file_size_limit"))
                return
            if max_mb <= 0:
                messagebox.showerror(self.t("app_name"), self.t("invalid_file_size_limit"))
                return
            max_bytes = int(max_mb * 1024 * 1024)

        folder = Path(self.output_folder.get()).expanduser()
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            messagebox.showerror(self.t("app_name"), f"{self.t('export_failed')}\n{exc}")
            return

        try:
            source = self.trim_to_alpha(self.source_image) if self.trim_edges.get() else self.source_image
            saved_count = 0
            warnings: list[str] = []
            for title, width, height in targets:
                output = self.render_size(source, width, height)
                name = safe_file_stem(title, "size")
                output_path = folder / f"{self.source_stem}_{name}_{width}x{height}.png"
                fits_limit, final_size = self.save_png_with_limit(output, output_path, max_bytes)
                if not fits_limit and max_bytes is not None:
                    warnings.append(f"{output_path.name} ({self.format_bytes(final_size)})")
                saved_count += 1
        except Exception as exc:
            messagebox.showerror(self.t("app_name"), f"{self.t('export_failed')}\n{exc}")
            return

        self.status.set(f"{self.t('export_complete')}: {saved_count}")
        message = f"{self.t('export_complete')}: {saved_count}\n{folder}"
        if warnings:
            message += "\n\n" + self.t("file_size_limit_warning") + "\n" + "\n".join(warnings[:8])
            if len(warnings) > 8:
                message += f"\n... {len(warnings) - 8}"
        messagebox.showinfo(self.t("app_name"), message)

    def trim_to_alpha(self, image: Image.Image) -> Image.Image:
        alpha = image.getchannel("A")
        box = alpha.getbbox()
        if box is None:
            return image
        return image.crop(box)

    def render_size(self, source: Image.Image, width: int, height: int) -> Image.Image:
        result = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        padding = max(0, min(40, int(self.padding_percent.get()))) / 100
        available_width = max(1, int(width * (1 - padding * 2)))
        available_height = max(1, int(height * (1 - padding * 2)))
        scale = min(available_width / source.width, available_height / source.height)
        resized_size = (
            max(1, int(round(source.width * scale))),
            max(1, int(round(source.height * scale))),
        )
        resized = source.resize(resized_size, Image.Resampling.LANCZOS)
        left = (width - resized.width) // 2
        top = (height - resized.height) // 2
        result.alpha_composite(resized, (left, top))
        return result

    def save_png_with_limit(
        self,
        image: Image.Image,
        path: Path,
        max_bytes: Optional[int],
    ) -> tuple[bool, int]:
        best_data = self.png_bytes(image)
        best_size = len(best_data)
        if max_bytes is None or best_size <= max_bytes:
            path.write_bytes(best_data)
            return True, best_size

        # Paletted PNG can be much smaller. We only use it when the user asked for a file-size limit.
        try:
            palette_image = image.quantize(colors=256, method=Image.Quantize.FASTOCTREE)
            palette_data = self.png_bytes(palette_image)
            if len(palette_data) < best_size:
                best_data = palette_data
                best_size = len(palette_data)
            if best_size <= max_bytes:
                path.write_bytes(best_data)
                return True, best_size
        except Exception:
            pass

        path.write_bytes(best_data)
        return False, best_size

    def png_bytes(self, image: Image.Image) -> bytes:
        buffer = io.BytesIO()
        image.save(buffer, format="PNG", optimize=True, compress_level=9)
        return buffer.getvalue()

    def format_bytes(self, size: int) -> str:
        if size >= 1024 * 1024:
            return f"{size / (1024 * 1024):.1f} {self.t('megabytes_short')}"
        if size >= 1024:
            return f"{size / 1024:.0f} KB"
        return f"{size} B"


class BackgroundWorkspace(tk.Toplevel):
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
        self.source_image: Optional[Image.Image] = None
        self.result_image: Optional[Image.Image] = None
        self.background_image: Optional[Image.Image] = None
        self.background_image_path: Optional[Path] = None
        self.current_path: Optional[Path] = None
        self.preview_photo: Optional[ImageTk.PhotoImage] = None
        self.preview_bounds = (0, 0, 0, 0)
        self.preview_scale = 1.0
        self.render_pending = False
        self.render_after_id: Optional[str] = None
        self.undo_stack: list[Image.Image] = []
        self.max_undo = 40
        self.active_stroke_mode: Optional[str] = None
        self.tolerance = tk.IntVar(value=34)
        self.softness = tk.IntVar(value=4)
        self.brush_size = tk.IntVar(value=28)
        self.manual_mode = tk.StringVar(value="erase")
        self.background_mode = tk.StringVar(value="transparent")
        self.background_color = "#ffffff"
        self.background_opacity = tk.IntVar(value=100)
        self.background_status = tk.StringVar(value=self.t("background_transparent"))
        self.shadow_blend = tk.BooleanVar(value=True)
        self.shadow_strength = tk.IntVar(value=65)
        self.show_result = tk.BooleanVar(value=True)
        self.fit_to_window = True
        self.zoom_scale = 1.0
        self.zoom_text = tk.StringVar(value=self.t("fit_view"))

        self.title(self.t("module_background_title"))
        self.geometry("1040x700")
        self.minsize(860, 560)
        open_over_parent(self, master, maximize=True)
        self.bind("<Control-z>", lambda _event: self.undo_last())

        root = ttk.Frame(self, padding=10)
        root.pack(fill=tk.BOTH, expand=True)

        toolbar = ttk.Frame(root)
        toolbar.pack(fill=tk.X, pady=(0, 8))
        ttk.Button(toolbar, text=self.t("load_image"), command=self.load_image).pack(side=tk.LEFT)
        self.remove_button = ttk.Button(
            toolbar, text=self.t("remove_background"), command=self.start_remove
        )
        self.remove_button.pack(side=tk.LEFT, padx=(6, 0))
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

        ttk.Label(side, text=self.t("background_engine"), font=("Segoe UI", 12, "bold")).pack(
            anchor=tk.W
        )
        engine_text = self.t("engine_rembg_ready") if rembg_available() else self.t("engine_fast_ready")
        self.engine_label = ttk.Label(side, text=engine_text, wraplength=250, foreground="#56616d")
        self.engine_label.pack(anchor=tk.W, pady=(4, 14))

        self._add_scale(side, "tolerance", self.tolerance, 1, 120)
        self._add_scale(side, "edge_softness", self.softness, 0, 18)

        ttk.Separator(side).pack(fill=tk.X, pady=14)
        ttk.Label(side, text=self.t("background_replacement"), font=("Segoe UI", 11, "bold")).pack(
            anchor=tk.W
        )
        bg_modes = ttk.Frame(side)
        bg_modes.pack(fill=tk.X, pady=(6, 8))
        ttk.Radiobutton(
            bg_modes,
            text=self.t("background_transparent"),
            value="transparent",
            variable=self.background_mode,
            command=self.background_changed,
        ).pack(anchor=tk.W)
        ttk.Radiobutton(
            bg_modes,
            text=self.t("background_color"),
            value="color",
            variable=self.background_mode,
            command=self.background_changed,
        ).pack(anchor=tk.W)
        ttk.Radiobutton(
            bg_modes,
            text=self.t("background_image"),
            value="image",
            variable=self.background_mode,
            command=self.background_changed,
        ).pack(anchor=tk.W)
        bg_buttons = ttk.Frame(side)
        bg_buttons.pack(fill=tk.X, pady=(0, 8))
        ttk.Button(bg_buttons, text=self.t("choose_color"), command=self.choose_background_color).pack(
            side=tk.LEFT
        )
        ttk.Button(
            bg_buttons,
            text=self.t("choose_image"),
            command=self.choose_background_image,
        ).pack(side=tk.LEFT, padx=(6, 0))
        self.background_sample = tk.Canvas(
            side, width=34, height=22, highlightthickness=1, highlightbackground="#8d949c"
        )
        self.background_sample.pack(anchor=tk.W, pady=(0, 8))
        self.draw_background_sample()
        self._add_scale(side, "background_opacity", self.background_opacity, 0, 100)
        ttk.Checkbutton(
            side,
            text=self.t("shadow_blend"),
            variable=self.shadow_blend,
            command=self.render_preview,
        ).pack(anchor=tk.W, pady=(2, 8))
        self._add_scale(side, "shadow_strength", self.shadow_strength, 0, 100)
        ttk.Label(side, textvariable=self.background_status, wraplength=250, foreground="#56616d").pack(
            anchor=tk.W
        )

        ttk.Separator(side).pack(fill=tk.X, pady=14)
        ttk.Label(side, text=self.t("manual_correction"), font=("Segoe UI", 11, "bold")).pack(
            anchor=tk.W
        )
        modes = ttk.Frame(side)
        modes.pack(fill=tk.X, pady=(6, 8))
        ttk.Radiobutton(
            modes,
            text=self.t("erase_more"),
            value="erase",
            variable=self.manual_mode,
        ).pack(anchor=tk.W)
        ttk.Radiobutton(
            modes,
            text=self.t("restore_area"),
            value="restore",
            variable=self.manual_mode,
        ).pack(anchor=tk.W)
        self._add_scale(side, "brush_size", self.brush_size, 3, 140)
        ttk.Label(
            side,
            text=self.t("manual_correction_hint"),
            wraplength=250,
            foreground="#56616d",
        ).pack(anchor=tk.W, pady=(0, 10))

        ttk.Separator(side).pack(fill=tk.X, pady=14)
        ttk.Label(side, text=self.t("how_it_works"), font=("Segoe UI", 11, "bold")).pack(anchor=tk.W)
        ttk.Label(
            side,
            text=self.t("background_module_hint"),
            wraplength=250,
            foreground="#56616d",
        ).pack(anchor=tk.W, pady=(4, 0))

        self.status = tk.StringVar(value=self.t("load_image_to_start"))
        ttk.Label(root, textvariable=self.status, foreground="#56616d").pack(anchor=tk.W, pady=(8, 0))
        if initial_image_path is not None:
            self.after(120, lambda: self.load_image_path(initial_image_path))

    def create_toolbar_menu(self, parent: ttk.Frame) -> ttk.Menubutton:
        button = ttk.Menubutton(parent, text=self.t("menu_button"))
        menu = tk.Menu(button, tearoff=False)

        file_menu = tk.Menu(menu, tearoff=False)
        file_menu.add_command(label=self.t("load_image"), command=self.load_image)
        file_menu.add_command(label=self.t("clear_workspace"), command=self.clear_workspace)

        export_menu = tk.Menu(menu, tearoff=False)
        export_menu.add_command(label=self.t("save_png"), command=self.save_png)
        export_menu.add_command(label=self.t("export_sizes"), command=self.open_size_export)

        send_menu = tk.Menu(menu, tearoff=False)
        send_menu.add_command(
            label=self.t("send_to_masks"),
            command=lambda: self.send_to_module("masks"),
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

    def _add_scale(self, parent: ttk.Frame, key: str, variable: tk.IntVar, start: int, end: int) -> None:
        row = ttk.Frame(parent)
        row.pack(fill=tk.X, pady=(0, 10))
        label_row = ttk.Frame(row)
        label_row.pack(fill=tk.X)
        ttk.Label(label_row, text=self.t(key)).pack(side=tk.LEFT)
        ttk.Label(label_row, textvariable=variable).pack(side=tk.RIGHT)
        ttk.Scale(
            row,
            from_=start,
            to=end,
            variable=variable,
            orient=tk.HORIZONTAL,
            command=lambda _value: self.request_render_preview(),
        ).pack(fill=tk.X)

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
        self.result_image = None
        self.undo_stack.clear()
        self.update_undo_button()
        self.fit_to_window = True
        self.update_zoom_text()
        self.current_path = path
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
        self.result_image = None
        self.background_image = None
        self.background_image_path = None
        self.current_path = None
        self.preview_photo = None
        self.preview_bounds = (0, 0, 0, 0)
        self.preview_scale = 1.0
        self.render_pending = False
        self.render_after_id = None
        self.undo_stack.clear()
        self.active_stroke_mode = None
        self.background_mode.set("transparent")
        self.background_color = "#ffffff"
        self.background_opacity.set(100)
        self.shadow_blend.set(True)
        self.shadow_strength.set(65)
        self.show_result.set(True)
        self.fit_to_window = True
        self.zoom_scale = 1.0
        self.background_status.set(self.t("background_transparent"))
        self.update_undo_button()
        self.update_zoom_text()
        if hasattr(self, "remove_button"):
            self.remove_button.configure(state=tk.NORMAL)
        self.draw_background_sample()
        self.status.set(self.t("workspace_cleared"))
        self.render_preview()

    def start_remove(self) -> None:
        if self.source_image is None:
            messagebox.showinfo(self.t("app_name"), self.t("load_image_to_start"))
            return
        self.push_undo()
        self.remove_button.configure(state=tk.DISABLED)
        self.status.set(self.t("removing_background"))
        source = self.source_image.copy()
        tolerance = int(self.tolerance.get())
        softness = int(self.softness.get())
        thread = threading.Thread(
            target=self._remove_in_thread,
            args=(source, tolerance, softness),
            daemon=True,
        )
        thread.start()

    def _remove_in_thread(self, source: Image.Image, tolerance: int, softness: int) -> None:
        try:
            result = remove_background(source, tolerance=tolerance, softness=softness)
        except Exception as exc:
            self.after(0, lambda: self._remove_failed(exc))
            return
        self.after(0, lambda: self._remove_done(result.image, result.engine_name))

    def _remove_done(self, image: Image.Image, engine_name: str) -> None:
        self.result_image = image
        self.show_result.set(True)
        self.remove_button.configure(state=tk.NORMAL)
        self.status.set(f"{self.t('background_removed')} {self.t('engine')}: {engine_name}")
        self.render_preview()

    def _remove_failed(self, exc: Exception) -> None:
        self.remove_button.configure(state=tk.NORMAL)
        if self.undo_stack:
            self.undo_stack.pop()
        self.update_undo_button()
        self.status.set(self.t("background_remove_failed"))
        messagebox.showerror(self.t("app_name"), f"{self.t('background_remove_failed')}\n{exc}")

    def save_png(self) -> None:
        image = self.compose_output_image()
        if image is None:
            messagebox.showinfo(self.t("app_name"), self.t("load_image_to_start"))
            return
        initial = "background_removed.png"
        if self.current_path:
            suffix = "with_bg" if self.background_mode.get() != "transparent" else "no_bg"
            initial = f"{self.current_path.stem}_{suffix}.png"
        target = filedialog.asksaveasfilename(
            title=self.t("save_png"),
            initialfile=initial,
            defaultextension=".png",
            filetypes=[("PNG", "*.png"), ("All files", "*.*")],
        )
        if not target:
            return
        image.save(target)
        self.status.set(f"{self.t('saved')}: {target}")

    def open_size_export(self) -> None:
        image = self.transparent_export_image()
        if image is None:
            messagebox.showinfo(self.t("app_name"), self.t("load_image_to_start"))
            return
        source_stem = self.current_path.stem if self.current_path else "background_result"
        SizeExportDialog(self, self.t, image, source_stem)

    def transparent_export_image(self) -> Optional[Image.Image]:
        if self.result_image is not None:
            return self.result_image.convert("RGBA").copy()
        if self.source_image is not None:
            return self.source_image.convert("RGBA").copy()
        return None

    def send_to_module(self, module_id: str) -> None:
        image = self.compose_output_image()
        if image is None:
            messagebox.showinfo(self.t("app_name"), self.t("load_image_to_start"))
            return
        if self.open_image_callback is None:
            messagebox.showinfo(self.t("app_name"), self.t("send_unavailable"))
            return
        folder = ensure_transfer_dir()
        source_stem = self.current_path.stem if self.current_path else "background_result"
        target = unique_png_path(folder, f"{source_stem}_background")
        image.save(target)
        self.open_image_callback(module_id, target)
        self.status.set(f"{self.t('sent_to_module')}: {target.name}")

    def render_preview(self) -> None:
        self.render_pending = False
        self.render_after_id = None
        x_view = self.canvas.xview()
        y_view = self.canvas.yview()
        self.canvas.delete("all")
        self.preview_bounds = (0, 0, 0, 0)
        self.preview_scale = 1.0
        foreground = self.current_foreground_image()
        width = max(self.canvas.winfo_width(), 1)
        height = max(self.canvas.winfo_height(), 1)
        if foreground is None:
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

        display_size = self.display_size_for_image(foreground, width - 24, height - 24)
        preview = self.build_preview_image(foreground, display_size)
        if self.should_show_checkerboard():
            canvas_image = self._checkerboard(preview.size)
            canvas_image.alpha_composite(preview)
        else:
            canvas_image = preview
        self.preview_photo = ImageTk.PhotoImage(canvas_image)
        x = 12 if canvas_image.width > width - 24 else max(12, (width - canvas_image.width) // 2)
        y = 12 if canvas_image.height > height - 24 else max(12, (height - canvas_image.height) // 2)
        self.preview_bounds = (x, y, canvas_image.width, canvas_image.height)
        self.canvas.configure(
            scrollregion=(
                0,
                0,
                max(width, canvas_image.width + 24),
                max(height, canvas_image.height + 24),
            )
        )
        self.canvas.create_image(x, y, anchor=tk.NW, image=self.preview_photo)
        if canvas_image.width > width or canvas_image.height > height:
            self.canvas.xview_moveto(x_view[0])
            self.canvas.yview_moveto(y_view[0])

    def request_render_preview(self) -> None:
        if self.render_pending:
            return
        self.render_pending = True
        self.render_after_id = self.after_idle(self.render_preview)

    def current_foreground_image(self) -> Optional[Image.Image]:
        if self.show_result.get() and self.result_image is not None:
            return self.result_image
        return self.source_image

    def build_preview_image(self, foreground: Image.Image, display_size: tuple[int, int]) -> Image.Image:
        foreground_preview = foreground.resize(display_size, Image.Resampling.LANCZOS).convert("RGBA")
        if not self.show_result.get() or self.background_mode.get() == "transparent":
            return foreground_preview
        background = self.build_background_layer(display_size)
        if background is None:
            return foreground_preview
        foreground_preview = self.prepare_foreground_for_background(foreground_preview, background)
        preview = background.copy()
        preview.alpha_composite(foreground_preview)
        return preview

    def should_show_checkerboard(self) -> bool:
        return self.show_result.get() and self.background_mode.get() == "transparent"

    def compose_output_image(self) -> Optional[Image.Image]:
        foreground = self.result_image or self.source_image
        if foreground is None:
            return None
        foreground = foreground.convert("RGBA")
        if self.background_mode.get() == "transparent":
            return foreground.copy()
        background = self.build_background_layer(foreground.size)
        if background is None:
            return foreground.copy()
        foreground = self.prepare_foreground_for_background(foreground, background)
        result = background.copy()
        result.alpha_composite(foreground)
        return result

    def build_background_layer(self, size: tuple[int, int]) -> Optional[Image.Image]:
        opacity = max(0, min(100, int(self.background_opacity.get())))
        if self.background_mode.get() == "color":
            r, g, b = self.hex_to_rgb(self.background_color)
            selected = Image.new("RGBA", size, (r, g, b, 255))
        elif self.background_mode.get() == "image" and self.background_image is not None:
            selected = self.cover_image(self.background_image, size)
            selected_base = Image.new("RGBA", size, (255, 255, 255, 255))
            selected_base.alpha_composite(selected)
            selected = selected_base
        else:
            return None
        white = Image.new("RGBA", size, (255, 255, 255, 255))
        if opacity <= 0:
            return white
        if opacity >= 100:
            return selected
        return Image.blend(white, selected, opacity / 100)

    def prepare_foreground_for_background(
        self, foreground: Image.Image, background: Image.Image
    ) -> Image.Image:
        if not self.shadow_blend.get():
            return foreground
        source_bg = self.estimate_source_background_color()
        strength = max(0, min(100, int(self.shadow_strength.get()))) / 100
        if strength <= 0:
            return foreground
        result = foreground.copy()
        result_pixels = result.load()
        background_pixels = background.load()
        width, height = result.size
        for y in range(height):
            for x in range(width):
                r, g, b, alpha = result_pixels[x, y]
                if alpha == 0:
                    continue
                bg_r, bg_g, bg_b, _bg_alpha = background_pixels[x, y]
                semi_transparent = alpha < 245
                close_to_old_bg = self.color_distance_sq((r, g, b), source_bg) < 90 * 90
                if not semi_transparent and not close_to_old_bg:
                    continue
                luma = int(0.299 * r + 0.587 * g + 0.114 * b)
                bg_luma = int(0.299 * bg_r + 0.587 * bg_g + 0.114 * bg_b)
                if luma < bg_luma:
                    shadow_factor = max(0.42, min(1.0, 0.55 + 0.45 * luma / 255))
                    target = (
                        int(bg_r * shadow_factor),
                        int(bg_g * shadow_factor),
                        int(bg_b * shadow_factor),
                    )
                else:
                    target = (bg_r, bg_g, bg_b)
                edge_weight = 1 - alpha / 255
                old_bg_weight = 0.35 if close_to_old_bg else 0
                amount = min(1.0, strength * max(edge_weight, old_bg_weight))
                result_pixels[x, y] = (
                    int(r * (1 - amount) + target[0] * amount),
                    int(g * (1 - amount) + target[1] * amount),
                    int(b * (1 - amount) + target[2] * amount),
                    alpha,
                )
        return result

    def choose_background_color(self) -> None:
        chosen = colorchooser.askcolor(color=self.background_color, title=self.t("choose_color"))
        if not chosen or not chosen[1]:
            return
        self.background_color = str(chosen[1])
        self.background_mode.set("color")
        self.draw_background_sample()
        self.background_changed()

    def choose_background_image(self) -> None:
        path = filedialog.askopenfilename(
            title=self.t("choose_image"),
            filetypes=[
                ("Images", "*.png;*.jpg;*.jpeg;*.webp;*.bmp"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return
        try:
            self.background_image = Image.open(path).convert("RGBA")
        except Exception as exc:
            messagebox.showerror(self.t("app_name"), f"{self.t('image_open_failed')}\n{exc}")
            return
        self.background_image_path = Path(path)
        self.background_mode.set("image")
        self.draw_background_sample()
        self.background_changed()

    def background_changed(self) -> None:
        mode = self.background_mode.get()
        if mode == "transparent":
            self.background_status.set(self.t("background_transparent"))
        elif mode == "color":
            self.background_status.set(f"{self.t('background_color')}: {self.background_color}")
        elif mode == "image" and self.background_image_path is not None:
            self.background_status.set(f"{self.t('background_image')}: {self.background_image_path.name}")
        else:
            self.background_status.set(self.t("choose_background_image_first"))
        self.draw_background_sample()
        self.show_result.set(True)
        self.render_preview()

    def draw_background_sample(self) -> None:
        if not hasattr(self, "background_sample"):
            return
        self.background_sample.delete("all")
        if self.background_mode.get() == "image" and self.background_image is not None:
            self.background_sample.create_rectangle(0, 0, 34, 22, fill="#dbe4f0", outline="")
            self.background_sample.create_text(17, 11, text="IMG", fill="#1f2933", font=("Segoe UI", 7))
            return
        fill = self.background_color if self.background_mode.get() == "color" else "#ffffff"
        self.background_sample.create_rectangle(0, 0, 34, 22, fill=fill, outline="")

    def cover_image(self, image: Image.Image, size: tuple[int, int]) -> Image.Image:
        width, height = size
        scale = max(width / image.width, height / image.height)
        resized = image.resize(
            (max(1, int(image.width * scale)), max(1, int(image.height * scale))),
            Image.Resampling.LANCZOS,
        )
        left = max(0, (resized.width - width) // 2)
        top = max(0, (resized.height - height) // 2)
        return resized.crop((left, top, left + width, top + height)).convert("RGBA")

    def hex_to_rgb(self, value: str) -> tuple[int, int, int]:
        color = value.strip().lstrip("#")
        if len(color) != 6:
            return (255, 255, 255)
        try:
            return (int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16))
        except ValueError:
            return (255, 255, 255)

    def estimate_source_background_color(self) -> tuple[int, int, int]:
        if self.source_image is None:
            return (255, 255, 255)
        image = self.source_image.convert("RGBA")
        width, height = image.size
        sample = max(2, min(width, height, 16))
        boxes = [
            (0, 0, sample, sample),
            (max(0, width - sample), 0, width, sample),
            (0, max(0, height - sample), sample, height),
            (max(0, width - sample), max(0, height - sample), width, height),
        ]
        pixels = image.load()
        colors: list[tuple[int, int, int]] = []
        for left, top, right, bottom in boxes:
            for y in range(top, bottom):
                for x in range(left, right):
                    colors.append(pixels[x, y][:3])
        if not colors:
            return (255, 255, 255)
        channels = []
        for index in range(3):
            channel = sorted(color[index] for color in colors)
            channels.append(channel[len(channel) // 2])
        return (channels[0], channels[1], channels[2])

    def color_distance_sq(
        self, first: tuple[int, int, int], second: tuple[int, int, int]
    ) -> int:
        return (
            (int(first[0]) - int(second[0])) ** 2
            + (int(first[1]) - int(second[1])) ** 2
            + (int(first[2]) - int(second[2])) ** 2
        )

    def begin_selected_stroke(self, event: tk.Event) -> None:
        self.begin_stroke(event, self.manual_mode.get())

    def begin_restore_stroke(self, event: tk.Event) -> None:
        self.begin_stroke(event, "restore")

    def begin_stroke(self, event: tk.Event, mode: str) -> None:
        if self.source_image is None:
            return
        point = self.preview_to_image(int(event.x), int(event.y))
        if point is None:
            return
        if self.result_image is None:
            self.result_image = self.source_image.copy()
        self.push_undo()
        self.active_stroke_mode = mode
        self.show_result.set(True)
        self.apply_brush(point[0], point[1], mode)
        self.render_preview()
        self.status.set(self.t("manual_correction_applied"))

    def continue_stroke(self, event: tk.Event) -> None:
        if not self.active_stroke_mode:
            return
        self.paint_at(event, self.active_stroke_mode)

    def end_stroke(self, _event: tk.Event) -> None:
        self.active_stroke_mode = None

    def paint_at(self, event: tk.Event, mode: str) -> None:
        if self.source_image is None:
            return
        if self.result_image is None:
            self.result_image = self.source_image.copy()
        self.show_result.set(True)
        point = self.preview_to_image(int(event.x), int(event.y))
        if point is None:
            return
        self.apply_brush(point[0], point[1], mode)
        self.render_preview()
        self.status.set(self.t("manual_correction_applied"))

    def push_undo(self) -> None:
        image = self.result_image or self.source_image
        if image is None:
            return
        self.undo_stack.append(image.copy())
        if len(self.undo_stack) > self.max_undo:
            self.undo_stack.pop(0)
        self.update_undo_button()

    def undo_last(self) -> None:
        if not self.undo_stack:
            return
        self.result_image = self.undo_stack.pop()
        self.show_result.set(True)
        self.update_undo_button()
        self.render_preview()
        self.status.set(self.t("undo_applied"))

    def update_undo_button(self) -> None:
        if hasattr(self, "undo_button"):
            self.undo_button.configure(state=tk.NORMAL if self.undo_stack else tk.DISABLED)

    def preview_to_image(self, canvas_x: int, canvas_y: int) -> Optional[tuple[int, int]]:
        image = self.current_foreground_image()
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
        if self.source_image is None or self.result_image is None:
            return
        result = self.result_image.convert("RGBA")
        source = self.source_image.convert("RGBA")
        radius = max(1, int(self.brush_size.get()) // 2)
        radius_sq = radius * radius
        left = max(0, center_x - radius)
        right = min(result.width - 1, center_x + radius)
        top = max(0, center_y - radius)
        bottom = min(result.height - 1, center_y + radius)
        result_pixels = result.load()
        source_pixels = source.load()
        for y in range(top, bottom + 1):
            dy_sq = (y - center_y) * (y - center_y)
            for x in range(left, right + 1):
                if (x - center_x) * (x - center_x) + dy_sq > radius_sq:
                    continue
                if mode == "restore":
                    result_pixels[x, y] = source_pixels[x, y]
                else:
                    r, g, b, _alpha = result_pixels[x, y]
                    result_pixels[x, y] = (r, g, b, 0)
        self.result_image = result

    def _display_image(self, image: Image.Image, max_width: int, max_height: int) -> Image.Image:
        display_width, display_height = self.display_size_for_image(image, max_width, max_height)
        return image.resize((display_width, display_height), Image.Resampling.LANCZOS).convert("RGBA")

    def display_size_for_image(
        self, image: Image.Image, max_width: int, max_height: int
    ) -> tuple[int, int]:
        if self.fit_to_window:
            scale = min(max_width / image.width, max_height / image.height)
            scale = max(0.02, scale)
        else:
            scale = self.zoom_scale
        display_width = max(1, int(round(image.width * scale)))
        display_height = max(1, int(round(image.height * scale)))
        max_display_side = 12000
        if display_width > max_display_side or display_height > max_display_side:
            limit = min(max_display_side / display_width, max_display_side / display_height)
            display_width = max(1, int(display_width * limit))
            display_height = max(1, int(display_height * limit))
            scale *= limit
        self.preview_scale = scale
        self.update_zoom_text()
        return (display_width, display_height)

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
