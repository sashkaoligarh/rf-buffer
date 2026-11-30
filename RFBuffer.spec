from pathlib import Path

root = Path(SPECPATH)
a = Analysis(
    [str(root / "tools/desktop_entry.py")], pathex=[str(root)],
    binaries=[(str(root / "out/action/RFBufferAction32.exe"), "action"),
              (str(root / "out/action/RFBufferAction32.dll"), "action")],
    datas=[(str(root / "rfbuffer/assets"), "rfbuffer/assets")],
    hiddenimports=[], hookspath=[], runtime_hooks=[], excludes=[], noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="RFBuffer",
          debug=False, strip=False, upx=False, console=False,
          icon=str(root / "out/build/RFBuffer.ico"))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="RFBuffer")
