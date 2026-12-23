"""
VARNA - Build Script

    python build.py                 build dist/VARNA (includes the speech model)
    python build.py --installer     also build the Inno Setup installer and the ZIP
    python build.py --out DIR       write build results to DIR instead of the project

Needs: pip install -r requirements-dev.txt
The installer also needs Inno Setup 6: https://jrsoftware.org/isinfo.php
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from version import __version__

ROOT = Path(__file__).resolve().parent
MODEL_REPO = "Systran/faster-whisper-base"
MODEL_FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")


def prepare_model(work: Path) -> Path:
    """Collect the Whisper model that ships with the app."""
    target = work / "model"
    target.mkdir(parents=True, exist_ok=True)
    from stt_engine import find_local_model

    local = find_local_model("base")
    for name in MODEL_FILES:
        if local:
            shutil.copy(local / name, target / name)  # follows cache symlinks
        else:
            from huggingface_hub import hf_hub_download
            shutil.copy(hf_hub_download(MODEL_REPO, name), target / name)
    return target


def write_version_file(work: Path) -> Path:
    """Windows file properties shown for VARNA.exe."""
    numbers = tuple(int(n) for n in __version__.split(".")) + (0,)
    path = work / "version_info.txt"
    path.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}),
  kids=[StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Nandan K S'),
      StringStruct('FileDescription', 'VARNA Voice Assistant'),
      StringStruct('FileVersion', '{__version__}'),
      StringStruct('ProductName', 'VARNA'),
      StringStruct('ProductVersion', '{__version__}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
""", encoding="utf-8")
    return path


def build_app(out: Path) -> Path:
    work = out / "build"
    work.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, VARNA_MODEL_DIR=str(prepare_model(work)),
               VARNA_VERSION_FILE=str(write_version_file(work)))
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "--log-level", "WARN",
         "--distpath", str(out / "dist"), "--workpath", str(work), str(ROOT / "varna.spec")],
        cwd=ROOT, env=env, check=True)
    app = out / "dist" / "VARNA"
    for required in ("VARNA.exe", "_internal/commands.json", "_internal/config.json",
                     "_internal/models/whisper/base/model.bin"):
        if not (app / required).is_file():
            sys.exit(f"Build is incomplete, missing: {required}")
    return app


def find_inno() -> str:
    candidates = [shutil.which("iscc")]
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
        if base:
            candidates.append(os.path.join(base, "Inno Setup 6", "ISCC.exe"))
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    sys.exit("Inno Setup 6 not found. Get it from https://jrsoftware.org/isinfo.php")


def build_installer(out: Path, app: Path) -> None:
    target = out / "installer_output"
    target.mkdir(parents=True, exist_ok=True)
    subprocess.run([find_inno(), "/Qp", f"/DAppVersion={__version__}", f"/DSourceDir={app}",
                    f"/O{target}", str(ROOT / "installer.iss")], check=True)
    shutil.make_archive(str(target / f"VARNA_v{__version__}-windows"), "zip", app.parent, "VARNA")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build VARNA")
    parser.add_argument("--installer", action="store_true")
    parser.add_argument("--out", type=Path, default=ROOT)
    args = parser.parse_args()
    out = args.out.resolve()

    app = build_app(out)
    print(f"Built {app}")
    if args.installer:
        build_installer(out, app)
        print(f"Installer and ZIP are in {out / 'installer_output'}")


if __name__ == "__main__":
    main()
