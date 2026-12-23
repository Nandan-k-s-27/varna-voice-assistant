"""
VARNA - File locations.

Bundled, read-only files (commands.json, assets, ...) live next to the code.
Files VARNA writes (logs, macros, the app index, ...) go to a per-user folder
when installed, because the install folder may be read-only and is replaced on
every update.
"""

import contextlib
import os
import shutil
import sys
from pathlib import Path


def is_frozen() -> bool:
    """True when running from the packaged executable."""
    return bool(getattr(sys, "frozen", False))


def resource_dir() -> Path:
    """Folder holding the files shipped with VARNA."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent / "_internal"))
    return Path(__file__).resolve().parent.parent


def user_data_dir() -> Path:
    """Writable folder for this user's data (created if missing)."""
    override = os.environ.get("VARNA_DATA_DIR")
    if override:
        path = Path(override)
    elif is_frozen():
        path = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "VARNA"
    else:
        path = resource_dir()
    path.mkdir(parents=True, exist_ok=True)
    return path


def resource_path(*parts: str) -> Path:
    return resource_dir().joinpath(*parts)


def user_data_path(*parts: str) -> Path:
    return user_data_dir().joinpath(*parts)


def migrate_legacy_file(name: str) -> None:
    """
    Copy a user file written by VARNA 2.3 and older into the user data folder.

    Those versions wrote next to the program files. Existing data always wins.
    """
    if not is_frozen():
        return
    source, target = resource_path(name), user_data_path(name)
    if source.is_file() and not target.exists():
        with contextlib.suppress(OSError):
            shutil.copy2(source, target)


def known_folder(name: str) -> Path:
    """
    Real location of Desktop, Documents, Downloads, ... for this user.

    Reads the registry because OneDrive and users can move these folders.
    """
    default = Path.home() / name
    value_names = {
        "Desktop": "Desktop",
        "Documents": "Personal",
        "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
        "Pictures": "My Pictures",
        "Music": "My Music",
        "Videos": "My Video",
    }
    if name not in value_names:
        return default
    try:
        import winreg

        key_path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            value, _ = winreg.QueryValueEx(key, value_names[name])
        folder = Path(os.path.expandvars(value))
        return folder if folder.exists() else default
    except (ImportError, OSError):
        return default
