# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['Kiwipet.py'],
    pathex=[],
    binaries=[],
    datas=[('Pretendard-Medium.otf', '.'), ('Pretendard-Bold.otf', '.')],
    hiddenimports=['PyQt5.QtSvg'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='Kiwipet',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    # Qt5 DLL을 UPX로 압축하면 플러그인 로드 실패/백신 오탐 위험 -> 비활성
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['Kiwipet_icon.ico'],
)
