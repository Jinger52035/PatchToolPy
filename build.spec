# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.utils.hooks import collect_dynamic_libs

_parser_binaries = collect_dynamic_libs('app.uasset.parser.uasset_parser_cy')

a = Analysis(
    ['main.py'],
    pathex=['.'],
    binaries=_parser_binaries,
    datas=[],
    hiddenimports=[
        'app.uasset.parser.uasset_parser_cy',
        'app.uasset.parser.backend',
        'app.uasset.parser.loader',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='PatchTool',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,          # 不显示控制台窗口
    icon=None,              # 可替换为 .ico 图标路径
)
