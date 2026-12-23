"""
VARNA - Window Manager
Smart application control using pygetwindow + AppManager fallback.

Provides:
  - Smart open  (restore if minimized, focus if running, launch if not)
  - Minimize / Maximize / Restore / Switch-to
  - Show Desktop  (Win+D)
  - Active window detection
  - Fallback to AppManager for unknown apps
"""

import os
import time

from utils.logger import get_logger

log = get_logger(__name__)

# Lazy-loaded AppManager reference (set by main.py)
_app_manager = None

def set_app_manager(mgr):
    """Set the AppManager instance for fallback lookups."""
    global _app_manager
    _app_manager = mgr

try:
    import pygetwindow as gw
    _HAS_GW = True
except ImportError:
    _HAS_GW = False
    log.warning("pygetwindow not installed — window intelligence disabled.")

try:
    import pyautogui
    pyautogui.FAILSAFE = False
    _HAS_AUTO = True
except ImportError:
    _HAS_AUTO = False

# Map friendly app names → process names for window title matching
_TITLE_HINTS = {
    "notepad": "Notepad",
    "chrome": "Google Chrome",
    "firefox": "Mozilla Firefox",
    "edge": "Edge",
    "msedge": "Edge",
    "vscode": "Visual Studio Code",
    "code": "Visual Studio Code",
    "word": "Word",
    "winword": "Word",
    "excel": "Excel",
    "powerpoint": "PowerPoint",
    "powerpnt": "PowerPoint",
    "calculator": "Calculator",
    "calc": "Calculator",
    "paint": "Paint",
    "mspaint": "Paint",
    "explorer": "File Explorer",
    "task manager": "Task Manager",
    "taskmgr": "Task Manager",
    "cmd": "Command Prompt",
    "powershell": "PowerShell",
}

# Map friendly names → executable for launching
_LAUNCH_MAP = {
    "notepad": "notepad",
    "chrome": "chrome",
    "firefox": "firefox",
    "edge": "msedge",
    "calculator": "calc",
    "paint": "mspaint",
    "file explorer": "explorer",
    "task manager": "taskmgr",
    "command prompt": "cmd",
    "powershell": "powershell",
    "vscode": "code",
    "word": "winword",
    "excel": "excel",
    "powerpoint": "powerpnt",
}


def _is_own_window(title: str) -> bool:
    return title.strip().lower() == "varna"


def _focus(win) -> bool:
    """
    Bring a window to the front.

    Windows may refuse to change focus, and pygetwindow then raises even
    though the app is running. That must never be treated as "not running",
    or every "open" would start another copy.
    """
    try:
        if win.isMinimized:
            win.restore()
            time.sleep(0.2)
        win.activate()
        return True
    except Exception as exc:
        log.info("Windows did not give focus to '%s': %s", win.title, exc)
    try:
        # Minimise and restore is the documented way around the focus lock.
        win.minimize()
        win.restore()
        return True
    except Exception as exc:
        log.warning("Could not focus '%s': %s", win.title, exc)
        return False


def _shell_open(name: str) -> bool:
    """Start a program by name, like the Run dialog. Never goes through a shell."""
    try:
        os.startfile(name)
        return True
    except OSError as exc:
        log.info("Windows could not start '%s': %s", name, exc)
        return False


class WindowManager:
    """Smart window management using pygetwindow."""

    # ------------------------------------------------------------------ #
    @staticmethod
    def _find_windows(app_name: str) -> list:
        """Find windows whose title contains the app hint with fuzzy fallback."""
        if not _HAS_GW:
            return []

        hint = _TITLE_HINTS.get(app_name.lower(), app_name)

        # 1. Exact substring match (fast)
        windows = []
        for w in gw.getAllWindows():
            # Exclude VARNA's own window to avoid self-focusing loops
            if w.title and _is_own_window(w.title):
                continue
            if w.title and hint.lower() in w.title.lower():
                windows.append(w)
        if windows:
            return windows

        # 2. Fuzzy fallback — match against all window titles
        import difflib
        all_windows = [w for w in gw.getAllWindows() if w.title and w.title.strip()]
        for w in all_windows:
            title_lower = w.title.lower()
            if _is_own_window(title_lower):
                continue
                
            # Check if any word in the title fuzzy-matches the app name
            title_words = title_lower.split()
            for word in title_words:
                ratio = difflib.SequenceMatcher(None, app_name.lower(), word).ratio()
                if ratio > 0.7:  # Tightened from 0.5
                    windows.append(w)
                    break
            # Also check whole title similarity
            if not windows or w not in windows:
                ratio = difflib.SequenceMatcher(None, app_name.lower(), title_lower).ratio()
                if ratio > 0.6:  # Tightened from 0.3
                    windows.append(w)

        return windows

    # ------------------------------------------------------------------ #
    def smart_open(self, app_name: str) -> tuple[str, str]:
        """
        Intelligently open an application:
          - If running & minimized → restore & focus
          - If running & visible  → bring to front
          - If not running        → launch new instance

        Returns:
            (action_taken, message)  e.g. ("restored", "Restored Notepad")
        """
        app_lower = app_name.lower().strip()

        windows = self._find_windows(app_lower)
        if windows:
            win = windows[0]
            was_minimized = win.isMinimized
            if not _focus(win):
                return "focused", f"{app_name} is already open"
            if was_minimized:
                return "restored", f"Restored {app_name}"
            return "focused", f"Focused {app_name}"

        return self._launch(app_name)

    # ------------------------------------------------------------------ #
    @staticmethod
    def _launch(app_name: str) -> tuple[str, str]:
        """Start one new instance and report what really happened."""
        app_lower = app_name.lower().strip()

        exec_name = _LAUNCH_MAP.get(app_lower)
        # "code" is a console script on PATH, so prefer the app index for it.
        if exec_name and exec_name != "code" and _shell_open(exec_name):
            log.info("Launched: '%s'", exec_name)
            return "launched", f"Opened {app_name}"

        if _app_manager:
            return _app_manager.launch(app_lower)

        if exec_name and _shell_open(exec_name):
            return "launched", f"Opened {app_name}"
        return "not_found", f"Could not find {app_name}."

    # ------------------------------------------------------------------ #
    def smart_open_new(self, app_name: str) -> tuple[str, str]:
        """Launch another instance even if the app is already running."""
        return self._launch(app_name)

    # ------------------------------------------------------------------ #
    def minimize(self, app_name: str) -> str:
        """Minimize the app window."""
        if not _HAS_GW:
            return "Cannot minimize — pygetwindow not installed."

        windows = self._find_windows(app_name)
        if windows:
            try:
                windows[0].minimize()
                log.info("Minimized: '%s'", windows[0].title)
                return f"Minimized {app_name}"
            except Exception as exc:
                return f"Could not minimize {app_name}: {exc}"
        return f"{app_name} is not running."

    # ------------------------------------------------------------------ #
    def maximize(self, app_name: str) -> str:
        """Maximize the app window."""
        if not _HAS_GW:
            return "Cannot maximize — pygetwindow not installed."

        windows = self._find_windows(app_name)
        if windows:
            try:
                windows[0].maximize()
                log.info("Maximized: '%s'", windows[0].title)
                return f"Maximized {app_name}"
            except Exception as exc:
                return f"Could not maximize {app_name}: {exc}"
        return f"{app_name} is not running."

    # ------------------------------------------------------------------ #
    def restore(self, app_name: str) -> str:
        """Restore a minimized app window."""
        if not _HAS_GW:
            return "Cannot restore — pygetwindow not installed."

        windows = self._find_windows(app_name)
        if windows:
            if _focus(windows[0]):
                return f"Restored {app_name}"
            return f"Could not restore {app_name}."
        return f"{app_name} is not running."

    # ------------------------------------------------------------------ #
    def switch_to(self, app_name: str) -> str:
        """Bring the app to front / focus it."""
        if not _HAS_GW:
            return "Cannot switch — pygetwindow not installed."

        windows = self._find_windows(app_name)
        if windows:
            if _focus(windows[0]):
                return f"Switched to {app_name}"
            return f"Could not switch to {app_name}."
        return f"{app_name} is not running."

    # ------------------------------------------------------------------ #
    @staticmethod
    def show_desktop() -> str:
        """Minimize all windows (Win+D)."""
        if _HAS_AUTO:
            pyautogui.hotkey("win", "d")
            log.info("Show desktop (Win+D)")
            return "Showing desktop."
        return "Cannot show desktop — pyautogui not installed."

    # ------------------------------------------------------------------ #
    @staticmethod
    def get_active_window_title() -> str | None:
        """Return the title of the currently focused window."""
        if not _HAS_GW:
            return None
        try:
            win = gw.getActiveWindow()
            return win.title if win else None
        except Exception:
            return None

    # ------------------------------------------------------------------ #
    def is_browser_active(self) -> str | None:
        """
        Check if the currently active window is a browser.

        Returns:
            Browser process name ("chrome", "msedge", "firefox") or None.
        """
        title = self.get_active_window_title()
        if not title:
            return None
        title_lower = title.lower()
        if "google chrome" in title_lower:
            return "chrome"
        if "edge" in title_lower:
            return "msedge"
        if "firefox" in title_lower or "mozilla" in title_lower:
            return "firefox"
        return None

    # ------------------------------------------------------------------ #
    def is_app_running(self, app_name: str) -> bool:
        """Check if any window for the app exists."""
        return len(self._find_windows(app_name)) > 0
