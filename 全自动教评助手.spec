# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['numpy', 'scipy', 'pandas', 'matplotlib', 'PIL', 'tkinter', 'IPython', 'jupyter', 'notebook', 'pytest', 'sphinx', 'sqlalchemy', 'lxml', 'bokeh', 'astropy', 'sklearn', 'cv2', 'PyQt5.QtWebEngine', 'PyQt5.QtWebEngineCore', 'PyQt5.QtWebEngineWidgets', 'PyQt5.QtQml', 'PyQt5.QtQuick', 'PyQt5.QtMultimedia', 'PyQt5.QtSql', 'PyQt5.QtNetwork', 'PyQt5.QtBluetooth', 'PyQt5.QtPositioning', 'PyQt5.QtPrintSupport', 'PyQt5.QtSensors', 'PyQt5.QtSerialPort', 'PyQt5.QtTest', 'PyQt5.QtXml', 'PyQt5.QtXmlPatterns'],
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
    name='全自动教评助手',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
