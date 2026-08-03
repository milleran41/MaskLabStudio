# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path


block_cipher = None
project = Path.cwd()
python_root = Path("C:/Users/Andreas/AppData/Local/Programs/Python/Python313")

a = Analysis(
    ["main.py"],
    pathex=[str(project)],
    binaries=[
        (str(python_root / "DLLs" / "tcl86t.dll"), "."),
        (str(python_root / "DLLs" / "tk86t.dll"), "."),
        (str(python_root / "DLLs" / "_tkinter.pyd"), "."),
    ],
    datas=[
        (str(project / "masklab_studio" / "languages"), "masklab_studio/languages"),
        (str(python_root / "Lib" / "tkinter"), "tkinter"),
        (str(python_root / "tcl"), "tcl"),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="MaskLabStudio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
