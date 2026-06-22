# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec to build the Windows .exe.

Build (from the project root, on Windows):
    pip install -r requirements.txt pyinstaller
    pyinstaller build/CrescentCommission.spec

Output: dist/CrescentCommission/CrescentCommission.exe  (one-folder build)
For a single-file build, set ONEFILE = True below.
"""
import os

ONEFILE = False
project_root = os.path.abspath(os.getcwd())

datas = [
    (os.path.join("app", "templates"), os.path.join("app", "templates")),
    (os.path.join("app", "static"), os.path.join("app", "static")),
]

hiddenimports = [
    "waitress",
    "openpyxl",
    "openpyxl.cell._writer",
]

a = Analysis(
    ["run.py"],
    pathex=[project_root],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)

if ONEFILE:
    exe = EXE(
        pyz, a.scripts, a.binaries, a.datas, [],
        name="CrescentCommission",
        console=False,
        icon=os.path.join("build", "app.ico") if os.path.exists(os.path.join("build", "app.ico")) else None,
    )
else:
    exe = EXE(
        pyz, a.scripts, [],
        name="CrescentCommission",
        console=False,
        exclude_binaries=True,
        icon=os.path.join("build", "app.ico") if os.path.exists(os.path.join("build", "app.ico")) else None,
    )
    coll = COLLECT(exe, a.binaries, a.datas, name="CrescentCommission")
