"""
VARNA - Universal App Manager
Scans, indexes, fuzzy-matches, launches, and closes ANY installed application.

Scan sources:
  - Start Menu shortcuts  (fastest, most reliable)
  - Program Files / Program Files (x86)
  - User AppData (Local + Roaming)
  - UWP / Microsoft Store apps via Get-StartApps

Cache:
  - apps.json — rebuilt on demand ("scan apps" / "refresh app list")

Closing:
  - Uses psutil to find running processes by name and terminate them
"""

import json
import os
import re
import subprocess
import threading
from difflib import get_close_matches
from pathlib import Path

from utils.logger import get_logger
from utils.paths import user_data_path

log = get_logger(__name__)

try:
    import psutil
    _HAS_PSUTIL = True
except ImportError:
    _HAS_PSUTIL = False
    log.warning("psutil not installed — dynamic app close disabled.")

_APPS_CACHE = user_data_path("apps.json")

# Setting to enable/disable dynamic app discovery
ALLOW_DYNAMIC_APPS = True

# Directories to skip during scanning (speed up & avoid noise)
_SKIP_DIRS = {
    "cache", "temp", "tmp", "__pycache__", "node_modules",
    ".git", ".vscode", "logs", "log", "crash", "crashpad",
    "locales", "resources", "swiftshader", "dictionaries",
}

# Exe names to ignore (system utilities, not user apps)
_IGNORE_EXES = {
    "uninstall.exe", "uninst.exe", "unins000.exe", "update.exe",
    "updater.exe", "setup.exe", "install.exe", "installer.exe",
    "crash_reporter.exe", "crashreporter.exe", "helper.exe",
    "nacl64.exe", "notification_helper.exe", "pwahelper.exe",
    "gpu_process.exe", "renderer.exe", "plugin_host.exe",
}

# Map common spoken names to their exe filename (overrides for tricky ones)
_NAME_OVERRIDES = {
    "chrome": "chrome",
    "google chrome": "chrome",
    "edge": "msedge",
    "microsoft edge": "msedge",
    "firefox": "firefox",
    "vscode": "code",
    "vs code": "code",
    "visual studio code": "code",
    "notepad": "notepad",
    "calculator": "calc",
    "paint": "mspaint",
    "word": "winword",
    "excel": "excel",
    "powerpoint": "powerpnt",
    "task manager": "taskmgr",
    "file explorer": "explorer",
    "command prompt": "cmd",
    "powershell": "powershell",
}


# Process names that differ from the launch name
_PROCESS_NAMES = {
    "calc": ("calculatorapp", "calculator"),
    "code": ("code",),
    "whatsapp": ("whatsapp", "whatsapp.root"),
    "teams": ("teams", "ms-teams"),
    "terminal": ("windowsterminal",),
    "windows terminal": ("windowsterminal",),
    "settings": ("systemsettings",),
}

# Never close these, whatever was heard
_PROTECTED_PROCESSES = frozenset({
    "system", "system idle process", "registry", "smss", "csrss", "wininit",
    "winlogon", "services", "lsass", "svchost", "dwm", "fontdrvhost",
    "sihost", "ctfmon", "audiodg", "explorer", "applicationframehost",
    "runtimebroker", "conhost", "varna",
})


def _close_windows_of(pids: set[int]) -> set[int]:
    """Politely ask the visible windows of these processes to close."""
    import win32con
    import win32gui
    import win32process

    asked: set[int] = set()

    def visit(hwnd, _):
        if win32gui.IsWindowVisible(hwnd):
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid in pids:
                try:
                    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                    asked.add(pid)
                except Exception as exc:  # e.g. the app runs as administrator
                    log.debug("Could not close window of PID %d: %s", pid, exc)
        return True

    win32gui.EnumWindows(visit, None)
    return asked


class AppManager:
    """Scans, indexes, and manages installed Windows applications."""

    def __init__(self, auto_scan: bool = True):
        self.apps: dict[str, dict] = {}  # name → {path, type, exe_name}
        self._load_cache()

        self._scan_lock = threading.Lock()

        if auto_scan and not self.apps:
            # Takes a while on a full disk, so don't hold up startup.
            log.info("No app cache found, scanning in the background.")
            threading.Thread(target=self.scan, daemon=True, name="AppScan").start()

    # ------------------------------------------------------------------ #
    # Scanning
    # ------------------------------------------------------------------ #

    def scan(self) -> int:
        """
        Scan the system for installed applications and rebuild the index.

        Returns:
            Number of apps found.
        """
        with self._scan_lock:
            return self._scan()

    def _scan(self) -> int:
        log.info("Scanning installed applications …")
        apps: dict[str, dict] = {}

        # 1. Start Menu shortcuts (fastest, best names)
        start_dirs = [
            Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path(os.environ.get("PROGRAMDATA", "C:\\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        ]
        for start_dir in start_dirs:
            if start_dir.exists():
                self._scan_shortcuts(start_dir, apps)

        # 2. Program Files
        for pf in [r"C:\Program Files", r"C:\Program Files (x86)"]:
            pf_path = Path(pf)
            if pf_path.exists():
                self._scan_directory(pf_path, apps, max_depth=3)

        # 3. User AppData
        appdata_local = Path(os.environ.get("LOCALAPPDATA", ""))
        appdata_roaming = Path(os.environ.get("APPDATA", ""))
        for ad in [appdata_local, appdata_roaming]:
            if ad.exists():
                self._scan_directory(ad, apps, max_depth=3)

        # 4. UWP / Store apps
        self._scan_uwp(apps)

        self.apps = apps
        self._save_cache()

        log.info("Scan complete: %d applications indexed.", len(apps))
        return len(apps)

    def _scan_shortcuts(self, directory: Path, apps: dict) -> None:
        """
        Index Start Menu shortcuts. They have the names people actually say.

        Runs on its own thread, because shutting COM down on a thread that
        still uses it elsewhere crashes the process.
        """
        worker = threading.Thread(target=self._read_shortcuts, args=(directory, apps), daemon=True)
        worker.start()
        worker.join()

    @staticmethod
    def _read_shortcuts(directory: Path, apps: dict) -> None:
        import pythoncom
        import win32com.client

        skip = ("uninstall", "uninst", "readme", "help", "manual", "license")
        pythoncom.CoInitialize()
        shell = None
        try:
            shell = win32com.client.Dispatch("WScript.Shell")
            for link in directory.rglob("*.lnk"):
                name = link.stem.lower().strip()
                if any(word in name for word in skip):
                    continue
                try:
                    target = Path(shell.CreateShortcut(str(link)).TargetPath)
                except Exception as exc:
                    log.debug("Unreadable shortcut %s: %s", link, exc)
                    continue
                if (target.suffix.lower() == ".exe" and target.name.lower() not in _IGNORE_EXES
                        and target.is_file()):
                    apps[name] = {"path": str(target), "type": "exe",
                                  "exe_name": target.stem.lower()}
        except Exception as exc:
            log.warning("Shortcut scan failed in %s: %s", directory, exc)
        finally:
            shell = None
            pythoncom.CoUninitialize()

    def _scan_directory(self, directory: Path, apps: dict, max_depth: int = 3) -> None:
        """Recursively scan a directory for .exe files (limited depth)."""
        try:
            for item in directory.iterdir():
                if item.is_dir():
                    dir_name = item.name.lower()
                    if dir_name in _SKIP_DIRS:
                        continue
                    if max_depth > 0:
                        self._scan_directory(item, apps, max_depth - 1)
                elif item.suffix.lower() == ".exe":
                    if item.name.lower() in _IGNORE_EXES:
                        continue
                    # Use parent folder name as app name (cleaner)
                    app_name = item.parent.name.lower().strip()
                    if not app_name or app_name in ("bin", "app", "application", "program files",
                                                     "program files (x86)", "local", "roaming"):
                        app_name = item.stem.lower()

                    # Only add if we don't already have a better entry
                    if app_name not in apps:
                        apps[app_name] = {
                            "path": str(item),
                            "type": "exe",
                            "exe_name": item.stem.lower(),
                        }
        except PermissionError:
            pass
        except Exception as exc:
            log.debug("Directory scan error: %s", exc)

    def _scan_uwp(self, apps: dict) -> None:
        """Scan UWP / Microsoft Store apps using Get-StartApps."""
        try:
            result = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "Get-StartApps | Select-Object Name, AppId | ConvertTo-Json"],
                capture_output=True, text=True, errors="replace", timeout=30,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if result.returncode == 0 and result.stdout.strip():
                data = json.loads(result.stdout)
                if isinstance(data, dict):
                    data = [data]
                for entry in data:
                    name = entry.get("Name", "").strip()
                    app_id = entry.get("AppId", "").strip()
                    if name and app_id and "!" in app_id:
                        # It's a UWP app
                        friendly = name.lower()
                        if friendly not in apps:
                            apps[friendly] = {
                                "path": app_id,
                                "type": "uwp",
                                "exe_name": friendly,
                            }
        except Exception as exc:
            log.debug("UWP scan error: %s", exc)

    # ------------------------------------------------------------------ #
    # Cache
    # ------------------------------------------------------------------ #

    def _load_cache(self) -> None:
        """Load cached app index from apps.json."""
        if _APPS_CACHE.exists():
            try:
                with open(_APPS_CACHE, "r", encoding="utf-8") as fh:
                    self.apps = json.load(fh)
                log.info("Loaded %d apps from cache.", len(self.apps))
            except (json.JSONDecodeError, IOError) as exc:
                log.warning("Cache load failed: %s", exc)
                self.apps = {}

    def _save_cache(self) -> None:
        """Save current app index to apps.json."""
        try:
            with open(_APPS_CACHE, "w", encoding="utf-8") as fh:
                json.dump(self.apps, fh, indent=2, ensure_ascii=False)
            log.info("Saved %d apps to cache.", len(self.apps))
        except IOError as exc:
            log.error("Cache save failed: %s", exc)

    # ------------------------------------------------------------------ #
    # Find / Match
    # ------------------------------------------------------------------ #

    def find(self, name: str) -> tuple[str | None, dict | None, list[str]]:
        """
        Find an app by name with fuzzy matching.

        Args:
            name: Spoken app name (e.g. "whatsapp", "watsapp", "spotify")

        Returns:
            (matched_name, app_info, suggestions)
            - If exact/fuzzy match → (name, {path, type, exe_name}, [])
            - If multiple similar → (None, None, [suggestion1, suggestion2, ...])
            - If not found → (None, None, [])
        """
        if not ALLOW_DYNAMIC_APPS:
            return None, None, []

        query = name.lower().strip()

        # Check overrides first (hardcoded common names)
        if query in _NAME_OVERRIDES:
            override_exe = _NAME_OVERRIDES[query]
            # Search in indexed apps by exe_name
            for app_name, info in self.apps.items():
                if info.get("exe_name") == override_exe:
                    return app_name, info, []

        # Exact match
        if query in self.apps:
            return query, self.apps[query], []

        # Check by exe_name
        for app_name, info in self.apps.items():
            if info.get("exe_name") == query:
                return app_name, info, []

        # Fuzzy match against all app names
        candidates = list(self.apps.keys())
        matches = get_close_matches(query, candidates, n=5, cutoff=0.6)

        if len(matches) == 1:
            match = matches[0]
            log.info("Fuzzy match: '%s' → '%s'", query, match)
            return match, self.apps[match], []

        if len(matches) > 1:
            # Check if one is much better than others
            # Use contains as a tiebreaker
            exact_contains = [m for m in matches if query in m or m in query]
            if len(exact_contains) == 1:
                return exact_contains[0], self.apps[exact_contains[0]], []
            log.info("Multiple fuzzy matches for '%s': %s", query, matches)
            return None, None, matches

        # No match
        log.info("No match found for '%s'", query)
        return None, None, []

    # ------------------------------------------------------------------ #
    # Launch
    # ------------------------------------------------------------------ #

    def launch(self, name: str) -> tuple[str, str]:
        """
        Launch an application by name.

        Returns:
            (action, message) — e.g. ("launched", "Opened WhatsApp")
        """
        if not ALLOW_DYNAMIC_APPS:
            return "error", "Dynamic apps are disabled."

        matched, info, suggestions = self.find(name)

        if suggestions:
            suggestion_text = ", ".join(suggestions[:3])
            return "suggest", suggestion_text

        if not matched or not info:
            return "not_found", f"Could not find {name}. Try 'scan apps' to update the app list."

        path = info["path"]
        app_type = info.get("type", "exe")

        # Launch exactly once. Retrying after an unclear error opens apps twice.
        try:
            if app_type == "uwp":
                os.startfile(f"shell:AppsFolder\\{path}")
            else:
                os.startfile(path, cwd=str(Path(path).parent))
        except OSError as exc:
            log.error("Launch failed for '%s': %s", matched, exc)
            return "error", f"Could not open {matched}."
        log.info("Launched '%s' -> %s", matched, path)
        return "launched", f"Opened {matched}"

    # ------------------------------------------------------------------ #
    # Close
    # ------------------------------------------------------------------ #

    def _process_names_for(self, name: str) -> set[str]:
        """
        Exact process names (without .exe) for a spoken app name.

        No fuzzy or partial matching: a misheard word must not close an
        unrelated program.
        """
        query = name.lower().strip().removesuffix(".exe")
        launch_name = _NAME_OVERRIDES.get(query, query)
        names = {query, query.replace(" ", ""), launch_name}
        for key in (query, launch_name):
            names.update(_PROCESS_NAMES.get(key, ()))
        info = self.apps.get(query)
        if info and info.get("type") == "exe":
            names.add(info["exe_name"].lower())
        return {n for n in names if n and n not in _PROTECTED_PROCESSES}

    def close(self, name: str, process: str | None = None) -> str:
        """
        Close a running application.

        Args:
            name: What the user called it.
            process: Its process name, if already known.

        Apps with a window are asked to close, so they can offer to save
        unsaved work. Only windowless ones are ended directly.
        """
        if not _HAS_PSUTIL:
            return "Cannot close apps, psutil is not installed."

        wanted = self._process_names_for(name)
        if process and process not in _PROTECTED_PROCESSES:
            wanted.add(process)
        own_pid = os.getpid()
        running: dict[int, "psutil.Process"] = {}
        for proc in psutil.process_iter(["name"]):
            stem = (proc.info["name"] or "").lower().removesuffix(".exe")
            if stem in wanted and proc.pid != own_pid:
                running[proc.pid] = proc
        if not running:
            return f"{name} is not running."

        asked = _close_windows_of(set(running))
        if asked:
            log.info("Asked '%s' to close (PIDs %s)", name, sorted(asked))
            return f"Closing {name}."

        ended = 0
        for proc in running.values():
            try:
                proc.terminate()
                ended += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied) as exc:
                log.warning("Could not end PID %d: %s", proc.pid, exc)
        if ended:
            log.info("Ended '%s' (%d processes)", name, ended)
            return f"Closed {name}."
        return f"I don't have permission to close {name}."

    # ------------------------------------------------------------------ #
    # Utility
    # ------------------------------------------------------------------ #

    def list_apps(self) -> list[str]:
        """Return all indexed app names (sorted)."""
        return sorted(self.apps.keys())

    def count(self) -> int:
        """Return number of indexed apps."""
        return len(self.apps)

    def has(self, name: str) -> bool:
        """Check if an app is in the index (exact or fuzzy)."""
        matched, info, _ = self.find(name)
        return matched is not None
