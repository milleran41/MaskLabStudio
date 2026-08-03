from __future__ import annotations

import tkinter as tk


def open_over_parent(window: tk.Toplevel, parent: tk.Misc, maximize: bool = True) -> None:
    try:
        window.transient(parent)
    except tk.TclError:
        pass
    try:
        window.lift(parent)
    except tk.TclError:
        window.lift()
    window.after(120, window.focus_force)
    if maximize:
        window.after(160, lambda: maximize_window(window))


def maximize_window(window: tk.Toplevel) -> None:
    try:
        window.state("zoomed")
    except tk.TclError:
        width = window.winfo_screenwidth()
        height = window.winfo_screenheight()
        window.geometry(f"{width}x{height}+0+0")


def restore_window(window: tk.Toplevel) -> None:
    try:
        window.state("normal")
    except tk.TclError:
        window.geometry("1040x700")


def is_maximized(window: tk.Toplevel) -> bool:
    try:
        return window.state() == "zoomed"
    except tk.TclError:
        return False
