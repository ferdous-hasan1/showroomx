# -*- mode: python ; coding: utf-8 -*-
"""
falcon_ev.spec — PyInstaller Specification for Falcon EV Showroom Management System.
Builds a standalone, native Windows executable with zero external runtime dependencies.
"""
import sys
import os
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

block_cipher = None

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

datas = [
    (os.path.join(BASE_DIR, 'assets'), 'assets'),
    (os.path.join(BASE_DIR, 'pages'), 'pages'),
    (os.path.join(BASE_DIR, 'ed25519_public.pem'), '.'),
]

# Include default database template if it exists
if os.path.exists(os.path.join(BASE_DIR, 'falcon_ev.db')):
    datas.append((os.path.join(BASE_DIR, 'falcon_ev.db'), '.'))

# Include reportlab fonts and data
try:
    datas += collect_data_files('reportlab')
except Exception:
    pass

hiddenimports = [
    'PyQt6',
    'PyQt6.QtCore',
    'PyQt6.QtGui',
    'PyQt6.QtWidgets',
    'PyQt6.QtPrintSupport',
    'reportlab',
    'reportlab.lib',
    'reportlab.platypus',
    'reportlab.pdfgen',
    'reportlab.lib.colors',
    'reportlab.lib.pagesizes',
    'reportlab.lib.styles',
    'reportlab.lib.units',
    'reportlab.lib.enums',
    'barcode',
    'barcode.writer',
    'PIL',
    'PIL.Image',
    'sqlite3',
    'cryptography',
    'cffi',
    'decimal',
    'hashlib',
    'secrets',
    'json',
    'csv',
    'ui_utils',
]

try:
    hiddenimports += collect_submodules('pages')
except Exception:
    pass

a = Analysis(
    ['main.py'],
    pathex=[BASE_DIR],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'matplotlib', 'pandas', 'numpy', 'scipy', 'unittest'],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

icon_path = os.path.join(BASE_DIR, 'assets', 'logo.ico')
if not os.path.exists(icon_path):
    icon_path = None

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='FalconEV',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon_path,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='FalconEV',
)
