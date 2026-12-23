# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for VARNA. Build with: python build.py"""

import os

from PyInstaller.utils.hooks import collect_data_files

datas = [
    ("config.json", "."),
    ("commands.json", "."),
    ("assets/*", "assets"),
    ("LICENSE", "."),
]
datas += collect_data_files("faster_whisper")  # voice-activity model

# build.py puts the speech model here, so the installed app works offline.
model_dir = os.environ.get("VARNA_MODEL_DIR")
if model_dir:
    datas.append((os.path.join(model_dir, "*"), "models/whisper/base"))

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "faster_whisper",
        "pystray._win32",
        "PIL.ImageTk",
        "PIL.ImageGrab",
        "win32com.client",
        "pythoncom",
        "pywintypes",
    ],
    excludes=[
        # Not used by VARNA, but dragged in when installed on the build machine.
        "torch", "torchvision", "torchaudio", "transformers", "sentence_transformers",
        "tensorflow", "keras", "scipy", "sklearn", "pandas", "matplotlib", "seaborn",
        "plotly", "pygame", "moviepy", "cv2", "imageio", "IPython", "ipykernel",
        "jupyter", "notebook", "numba", "llvmlite", "bokeh", "altair", "streamlit",
        "dash", "sqlalchemy", "pytest", "lxml", "bs4", "botocore", "boto3", "dask",
        "pyttsx3", "vosk",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VARNA",
    console=False,
    # UPX-packed files are a common cause of antivirus false alarms.
    upx=False,
    icon="assets/varna_logo.ico",
    version=os.environ.get("VARNA_VERSION_FILE"),
)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name="VARNA")
