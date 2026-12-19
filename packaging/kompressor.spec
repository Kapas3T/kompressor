# PyInstaller recipe for the Windows build. packaging/build.ps1 runs it after fetching FFmpeg.
from pathlib import Path

HERE = Path(SPECPATH)
ROOT = HERE.parent
ASSETS = ROOT / "assets"

a = Analysis(
    [str(ROOT / "kompressor.py")],
    pathex=[str(ROOT)],
    datas=[
        (str(ASSETS / "kompressor.ico"), "assets"),
        (str(ASSETS / "kompressor-256.png"), "assets"),
        (str(ASSETS / "fonts"), "assets/fonts"),
        (str(HERE / "build" / "ffmpeg" / "bin"), "ffmpeg"),  # ffmpeg, ffprobe, ffplay and their DLLs
        (str(HERE / "THIRD-PARTY.txt"), "."),
    ],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Kompressor",
    console=False,
    icon=str(ASSETS / "kompressor.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="Kompressor")
