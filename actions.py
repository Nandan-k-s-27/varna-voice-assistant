"""
VARNA - Carries out recognised commands: windows, keyboard, files, clipboard.

Every function takes the parsed command and the shared services. HANDLERS maps
the kind of command to its function.
"""

import ctypes
import datetime
import os
import time

import pyautogui
import pyperclip
from PIL import ImageGrab

from dictation import replace_symbols, starts_new_word
from file_search import find_files
from key_commands import KEY_ACTIONS
from parser import ParseResult
from services import Services
from utils.logger import get_logger
from utils.paths import known_folder

log = get_logger(__name__)

# The default ends the program when the mouse rests in a screen corner.
pyautogui.FAILSAFE = False

_WHEEL_NOTCH = 120  # Windows counts 120 units per notch; pyautogui sends raw units


def _press_all(*keys: str, pause: float = 0.05) -> None:
    """Press keys or key combinations ("ctrl+f") one after another."""
    for key in keys:
        pyautogui.hotkey(*key.split("+"))
        time.sleep(pause)


def _dismiss_popup() -> None:
    """Close a popup or find bar that would swallow the next key."""
    pyautogui.press("escape")
    time.sleep(0.08)


def _enter_text(text: str, open_with: str | None = None, wait: float = 0.3) -> None:
    """Type text and press Enter, optionally after opening an input field."""
    if open_with:
        _press_all(open_with, pause=wait)
    pyautogui.write(text, interval=0.03)
    time.sleep(0.1)
    pyautogui.press("enter")


# ---------------------------------------------------------------------- #
# Apps and windows
# ---------------------------------------------------------------------- #
def scan_apps(result: ParseResult, app: Services) -> None:
    if result.app_scan_action == "scan":
        app.reply("Scanning installed applications. This may take a moment.", "Scanning ...")
        count = app.app_mgr.scan()
        app.reply(f"Scan complete. Found {count} applications.", f"{count} apps indexed")
        return
    apps = app.app_mgr.list_apps()
    if apps:
        app.reply(f"You have {len(apps)} apps indexed. Some include: {', '.join(apps[:10])}.",
                  f"{len(apps)} apps")
    else:
        app.reply("No apps indexed yet. Say 'scan apps' to build the list.", "No apps")


def close_app(result: ParseResult, app: Services) -> None:
    if not result.close_target:
        app.speaker.say("Which application should I close?")
        return
    app.reply(app.app_mgr.close(result.close_target, result.close_process))
    app.context.update_after_command(f"close {result.close_target}")


def control_window(result: ParseResult, app: Services) -> None:
    action, target = result.window_action, result.window_target
    windows, context = app.win_mgr, app.context

    if action == "show_desktop":
        app.reply(windows.show_desktop(), "Desktop")
    elif action == "close_this":
        title = context.get_active_window_title() or ""
        pyautogui.hotkey("alt", "f4")
        app.reply(f"Closed {title.split(' - ')[-1] if ' - ' in title else 'window'}")
    elif action == "minimize_this":
        app.reply(windows.minimize_active())
    elif action == "maximize_this":
        app.reply(windows.maximize_active())
    elif action == "restore_last":
        if context.last_app:
            app.reply(windows.restore(context.last_app))
        else:
            app.reply("No last window to restore.")
    elif not target:
        app.speaker.say("Which application?")
    elif action == "smart_open":
        outcome, message = windows.smart_open(target)
        if outcome == "suggest":
            app.reply(f"I found similar apps: {message}. Which one did you mean?", f"Similar: {message}")
            return
        app.reply(message)
        if outcome not in ("not_found", "error"):
            context.update_after_command(f"open {target}")
    elif action == "open_new":
        _, message = windows.smart_open_new(target)
        app.reply(message)
        context.update_after_command(f"open {target}")
    elif action == "minimize":
        app.reply(windows.minimize(target))
    elif action == "maximize":
        app.reply(windows.maximize(target))
    elif action == "restore":
        app.reply(windows.restore(target))
    elif action == "switch":
        app.reply(windows.switch_to(target))
        context.update_after_command(f"switch to {target}")


def run_diagnostics(result: ParseResult, app: Services) -> None:
    app.speaker.say("Starting system diagnostics.")
    count = app.app_mgr.count()
    checks = [
        "Window tracking OK" if app.context.get_active_window_title()
        else "Window tracking WARNING (No active window found)",
        f"App index OK ({count} apps)" if count else "App index EMPTY (Try saying 'scan apps')",
    ]
    summary = ". ".join(checks)
    log.info("Diagnostics: %s", summary)
    app.reply(f"Diagnostics complete. {summary}", "Diagnostics done")


# ---------------------------------------------------------------------- #
# Keyboard and mouse
# ---------------------------------------------------------------------- #
_TAB_ACTIONS = {
    "close": ("ctrl+w", "Closed tab"),
    "new": ("ctrl+t", "Opened new tab"),
    "next": ("ctrl+tab", "Switched to next tab"),
    "prev": ("ctrl+shift+tab", "Switched to previous tab"),
    "reopen": ("ctrl+shift+t", "Reopened last tab"),
}


def control_tab(result: ParseResult, app: Services) -> None:
    if result.tab_action == "numbered" and result.tab_number:
        keys, message = f"ctrl+{result.tab_number}", f"Switched to tab {result.tab_number}"
    elif result.tab_action in _TAB_ACTIONS:
        keys, message = _TAB_ACTIONS[result.tab_action]
    else:
        return
    _dismiss_popup()
    _press_all(keys)
    app.reply(message)


def type_text(result: ParseResult, app: Services) -> None:
    text = replace_symbols(result.typing_text or "")
    if not text:
        return
    _dismiss_popup()
    app.speaker.say(f"Typing: {text}")
    if starts_new_word(text):
        pyautogui.press("space")
    pyautogui.write(text, interval=0.03)
    if result.typing_press_enter:
        time.sleep(0.2)
        pyautogui.press("enter")
    app.tray.update_result(f"{'Sent' if result.typing_press_enter else 'Typed'}: {text[:30]}")


_VOLUME_KEYS = {
    "mute": (0xAD, "Toggled mute."),
    "down": (0xAE, "Volume down."),
    "up": (0xAF, "Volume up."),
}
_KEY_UP = 0x0002


def change_volume(result: ParseResult, app: Services) -> None:
    key, message = _VOLUME_KEYS[result.volume_action]
    ctypes.windll.user32.keybd_event(key, 0, 0, 0)
    ctypes.windll.user32.keybd_event(key, 0, _KEY_UP, 0)
    app.reply(message)


# Escape would close what these act on.
_KEEP_POPUP = frozenset({
    "escape", "find", "emoji_picker", "notification_center", "run_dialog", "task_manager", "close_window",
})


def press_key(result: ParseResult, app: Services) -> None:
    key = result.key_name
    if key not in _KEEP_POPUP:
        _dismiss_popup()
    if key == "select_line":
        _press_all("home", "shift+end")
    elif key == "copy_all":
        _press_all("ctrl+a", "ctrl+c", pause=0.1)
    else:
        pyautogui.hotkey(*KEY_ACTIONS[key][0])
    app.reply(KEY_ACTIONS[key][1])
    log.info("Key press: %s", key)


def select_text(result: ParseResult, app: Services) -> None:
    action, target, count = result.selection_action, result.selection_target, result.selection_count
    _dismiss_popup()
    if action == "select_line":
        _press_all("home", "shift+end")
        app.reply("Selected line")
    elif action == "select_word":
        _press_all("ctrl+shift+left")
        app.reply("Selected word")
    elif action == "select_next":
        _press_all(*["ctrl+shift+right"] * count)
        app.reply(f"Selected next {count} words")
    elif action == "select_prev":
        _press_all(*["ctrl+shift+left"] * count)
        app.reply(f"Selected previous {count} words")
    elif action == "go_to_line":
        _enter_text(str(target), open_with="ctrl+g", wait=0.4)
        app.reply(f"Jumped to line {target}")
    elif action == "select_word_name":
        if not (target or "").strip():
            app.speaker.say("No word specified to select.")
            return
        # The match stays selected after the find bar is closed. The second
        # Escape is for Notepad's "Cannot find" message.
        _press_all("ctrl+f", "ctrl+a", pause=0.3)
        _enter_text(target)
        time.sleep(0.2)
        _press_all("escape", "escape", pause=0.15)
        app.reply(f"Looked for {target}")


_SCROLL_KEYS = {
    "top": ("ctrl+home", "Scrolled to top"),
    "bottom": ("ctrl+end", "Scrolled to bottom"),
    "page_down": ("pagedown", "Page down"),
    "page_up": ("pageup", "Page up"),
}


def scroll(result: ParseResult, app: Services) -> None:
    _dismiss_popup()
    if result.scroll_special:
        keys, message = _SCROLL_KEYS[result.scroll_special]
        _press_all(keys)
    else:
        direction, notches = result.scroll_direction, result.scroll_amount
        pyautogui.scroll((notches if direction == "up" else -notches) * _WHEEL_NOTCH)
        size = " a little" if notches <= 2 else " a lot" if notches >= 15 else ""
        message = f"Scrolled{size} {direction}"
    app.reply(message)


_NAVIGATION_KEYS = {
    "back": ("alt+left", "Went back"),
    "forward": ("alt+right", "Went forward"),
    "refresh": ("f5", "Refreshed page"),
    "address_bar": ("ctrl+l", "Focused address bar"),
}


def navigate(result: ParseResult, app: Services) -> None:
    """Browser and File Explorer navigation in the current window."""
    action, target = result.nav_action, result.nav_target
    _dismiss_popup()
    if action in _NAVIGATION_KEYS:
        keys, message = _NAVIGATION_KEYS[action]
        _press_all(keys)
        app.reply(message)
    elif action in ("drive", "this_pc", "known_folder"):
        if action == "drive":
            place, name = target, f"{target[0]} drive"
        elif action == "this_pc":
            place, name = "This PC", "This PC"
        else:
            place, name = str(known_folder(target)), target
        if action != "this_pc" and not os.path.exists(place):
            app.reply(f"{name} not found")
            return
        _enter_text(place, open_with="ctrl+l")
        app.reply(f"Navigated to {name}")
    elif action == "open_folder":
        _press_all("f6", pause=0.2)  # moves the focus to Explorer's file list
        _enter_text(target)
        app.reply(f"Opened {target}")
    elif action == "explorer_search":
        _enter_text(target, open_with="ctrl+e", wait=0.4)
        app.reply(f"Searching for {target}")


def open_search_result(result: ParseResult, app: Services) -> None:
    number = result.result_number
    app.speaker.say(f"Opening result {number}")
    # Roughly two links per result, after three page controls.
    _press_all(*["tab"] * (number * 2 + 3), pause=0.08)
    pyautogui.press("enter")
    app.tray.update_result(f"Opened result {number}")


def use_whatsapp(result: ParseResult, app: Services) -> None:
    """WhatsApp Desktop, through its keyboard shortcuts."""
    if result.whatsapp_action == "open_chat":
        number = result.chat_number
        _press_all("escape", "ctrl+f", "escape", pause=0.2)  # focus the chat list
        _press_all(*["down"] * number, "enter", pause=0.1)
        app.reply(f"Opened chat {number}")
    elif result.whatsapp_action == "search_contact":
        contact = result.whatsapp_target
        _press_all("ctrl+k", pause=0.5)
        pyautogui.write(contact, interval=0.04)
        time.sleep(0.8)  # wait for the search results
        pyautogui.press("enter")
        app.reply(f"Opening chat with {contact}")
    elif result.whatsapp_action == "new_chat":
        _press_all("ctrl+n")
        app.reply("Starting new chat")


def search_in_tab(query: str, app: Services) -> bool:
    """Search in the current tab if a browser is active. Returns True if done."""
    if not app.win_mgr.is_browser_active():
        return False
    app.reply(f"Searching in current tab: {query}", "In-tab search")
    _enter_text(query, open_with="ctrl+l")
    return True


# ---------------------------------------------------------------------- #
# Clipboard, screenshots, files, monitoring
# ---------------------------------------------------------------------- #
def read_clipboard(result: ParseResult, app: Services) -> None:
    try:
        content = pyperclip.paste()
    except pyperclip.PyperclipException as exc:
        log.warning("Clipboard: %s", exc)
        app.reply("I could not read the clipboard.")
        return
    if content.strip():
        app.reply(f"Your clipboard contains: {content[:200]}", "Clipboard read")
    else:
        app.reply("Your clipboard is empty.")


def use_clipboard_history(result: ParseResult, app: Services) -> None:
    if result.clipboard_action == "open":
        _press_all("win+v")
        app.reply("Opened clipboard history")
    elif result.clipboard_action == "paste_nth":
        number = result.clipboard_index
        _press_all("win+v", pause=0.5)
        _press_all(*["down"] * (number - 1), "enter", pause=0.1)
        app.reply(f"Pasted item {number}")


def take_screenshot(result: ParseResult, app: Services) -> None:
    """Save a picture of all screens to the desktop, never over an existing file."""
    name = result.screenshot_name or datetime.datetime.now().strftime("screenshot_%Y%m%d_%H%M%S")
    folder = known_folder("Desktop")
    path, number = folder / f"{name}.png", 2
    while path.exists():
        path = folder / f"{name}_{number}.png"
        number += 1
    try:
        ImageGrab.grab(all_screens=True).save(path)
    except OSError as exc:
        log.error("Screenshot failed: %s", exc)
        app.reply("I could not take the screenshot.", "Screenshot failed")
        return
    log.info("Screenshot saved: %s", path)
    app.reply("Screenshot saved on your desktop.", f"Saved: {path.name}")


def search_files(result: ParseResult, app: Services) -> None:
    query = result.file_search_query or ""
    app.reply(f"Searching for {query}", "Searching ...")
    files = find_files(query)
    if not files:
        app.reply("No files found.")
        return
    for path in files[:20]:
        log.info("Found file: %s", path)
    first = os.path.basename(files[0])
    count = f"{len(files)} file{'s' if len(files) != 1 else ''}"
    app.reply(f"Found {count}. The first one is {first}.", f"{count}: {first}")


def monitor_process(result: ParseResult, app: Services) -> None:
    process = result.monitor_process
    if result.monitor_action == "stop":
        app.reply(app.monitor.stop(), "Monitor stopped")
    elif result.monitor_action == "start" and process:
        app.reply(app.monitor.start(process), f"Monitoring: {process}")
    elif result.monitor_action == "check" and process:
        app.reply(app.monitor.get_status(process), f"Checked {process}")


# ParseResult flag -> function. The first flag that is set decides.
HANDLERS = (
    ("is_clipboard", read_clipboard),
    ("is_tab", control_tab),
    ("is_app_scan", scan_apps),
    ("is_dynamic_close", close_app),
    ("is_window", control_window),
    ("is_typing", type_text),
    ("is_volume", change_volume),
    ("is_key_press", press_key),
    ("is_selection", select_text),
    ("is_scroll", scroll),
    ("is_navigation", navigate),
    ("is_result_click", open_search_result),
    ("is_clipboard_history", use_clipboard_history),
    ("is_whatsapp", use_whatsapp),
    ("is_monitor", monitor_process),
    ("is_screenshot", take_screenshot),
    ("is_file_search", search_files),
    ("is_diagnostics", run_diagnostics),
)
