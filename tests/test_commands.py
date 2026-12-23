"""Wake word, pausing, suggestions, scrolling and which commands exist."""

import json
import threading
from unittest.mock import MagicMock

import pyautogui
import pytest

import actions
import assistant
import window_manager
from actions import HANDLERS
from key_commands import KEY_ACTIONS, SPOKEN_KEYS
from parser import Parser, ParseResult
from tests.conftest import ROOT
from tests.test_single_execution import app  # noqa: F401  (fixture)
from transcript import split_wake_word
from tray import TrayUI


@pytest.mark.parametrize("heard, rest, addressed", [
    ("varna, open notepad", "open notepad", True),
    ("Hey Varna open chrome", "open chrome", True),
    ("varana, what time is it?", "what time is it?", True),
    ("varna", "", True),
    ("hello varna", "hello", True),
    ("open notepad", "open notepad", False),
    ("close varna", "close varna", False),
    ("thank you varna", "thank you varna", False),
    ("barnacle facts", "barnacle facts", False),
])
def test_wake_word(heard, rest, addressed):
    assert split_wake_word(heard) == (rest, addressed)


def test_wake_word_works_for_typing_and_exit(app):  # noqa: F811
    app.say("varna, type hello")
    assert app.keyboard.write.call_args.args == ("hello",)
    assert app.say("varna exit") is True


def test_required_wake_word(app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(assistant, "section", lambda _: {"require_wake_word": True})
    app.say("open notepad")
    assert app.say("exit") is False
    app.win_mgr.smart_open.assert_not_called()
    app.say("varna")  # opens a short window for one command
    app.say("open notepad")
    app.say("open chrome")
    app.win_mgr.smart_open.assert_called_once_with("notepad")
    app.say("varna open chrome")
    app.win_mgr.smart_open.assert_called_with("chrome")


def test_pause_by_voice(app):  # noqa: F811
    assert app.say("pause listening") is False
    assert app.paused.is_set()


def test_pause_from_the_menu():
    paused = threading.Event()
    tray = TrayUI(paused=paused)
    assert tray._pause_label() == "Pause listening"
    tray._toggle_pause()
    assert paused.is_set() and tray._pause_label() == "Resume listening"
    tray._toggle_pause()
    assert not paused.is_set()


def test_background_talk_is_not_answered(app):  # noqa: F811
    app.say("this is my dear")
    app.speaker.say.assert_not_called()
    app.say("varna this is my dear")
    app.speaker.say.assert_called_once()


@pytest.mark.parametrize("answer, calls", [(True, 1), (False, 0), (None, 0)])
def test_suggestion_needs_a_yes(app, monkeypatch, answer, calls):  # noqa: F811
    monkeypatch.setattr(app.parser, "suggest", lambda _: "open notepad")
    monkeypatch.setattr(app.parser, "parse", MagicMock(
        side_effect=[ParseResult(), Parser().parse("open notepad")]))
    app.listener.ask_yes_no.return_value = answer
    app.say("open the thing")
    assert app.win_mgr.smart_open.call_count == calls


@pytest.mark.parametrize("phrase", ["shut done", "restart computr", "empty recycle bim", "permanently deleet"])
def test_nothing_destructive_is_suggested(phrase):
    parser = Parser()
    suggestion = parser.suggest(phrase)
    assert suggestion is None or not parser.parse(suggestion).needs_confirmation


@pytest.mark.parametrize("phrase, units", [
    ("scroll down", -5 * 120), ("scroll up", 5 * 120), ("scroll down a little", -2 * 120),
    ("scroll a little down", -2 * 120), ("scroll down little bit", -2 * 120),
    ("scroll down a lot", -15 * 120), ("scroll up a lot", 15 * 120), ("scroll down 10", -10 * 120),
])
def test_scrolling_moves_whole_notches(app, phrase, units):  # noqa: F811
    app.say(phrase)
    app.keyboard.scroll.assert_called_once_with(units)


@pytest.mark.parametrize("phrase, typed", [("type, how are you?", "how are you?"), ("type: hello", "hello")])
def test_comma_after_type(app, phrase, typed):  # noqa: F811
    app.say(phrase)
    app.keyboard.write.assert_called_once()
    assert app.keyboard.write.call_args.args == (typed,)


def test_minimize_this_really_minimizes(monkeypatch):
    calls = []
    monkeypatch.setattr(window_manager.win32gui, "GetForegroundWindow", lambda: 42)
    monkeypatch.setattr(window_manager.win32gui, "GetClassName", lambda _: "Notepad")
    monkeypatch.setattr(window_manager.win32gui, "ShowWindow", lambda *a: calls.append(a))
    assert window_manager.WindowManager.minimize_active() == "Minimized this window"
    assert calls == [(42, 6)]


def test_every_spoken_key_has_an_action():
    assert set(SPOKEN_KEYS.values()) <= set(KEY_ACTIONS) | {"select_line"}


def test_every_known_phrase_runs(app, monkeypatch):  # noqa: F811
    """Runs all phrases with a fake keyboard, launcher, screen and PowerShell."""
    for name in ("ctypes", "pyperclip", "ImageGrab"):
        monkeypatch.setattr(actions, name, MagicMock())
    actions.pyperclip.paste.return_value = "copied"
    actions.pyperclip.PyperclipException = RuntimeError
    monkeypatch.setattr(actions, "find_files", lambda _: ["report.pdf"])
    app.app_mgr.list_apps.return_value = ["notepad"]
    app.app_mgr.count.return_value = 1
    app.listener.ask_yes_no.return_value = True
    app.executor.run_chain.return_value = (True, "")
    commands = json.loads((ROOT / "commands.json").read_text(encoding="utf-8"))
    phrases = {k for part in commands.values() if isinstance(part, dict) for k in part if not k.startswith("_")}
    phrases |= set(SPOKEN_KEYS) | {
        "go to line 5", "select next 3 words", "select hello", "go to d drive", "go to downloads", "open result 2",
        "paste second item", "open chat 2", "find report pdf", "monitor chrome", "stop monitoring", "list apps",
        "scan apps", "run diagnostics", "tab 3", "minimize notepad", "maximize notepad", "restore notepad",
        "switch to chrome", "close spotify", "search blue shoes", "set reminder", "session status", "repeat",
        "whenever i say work do open notepad and open chrome", "work", "list macros", "delete macro work",
    }
    for phrase in sorted(phrases):
        assistant.process_command(phrase, app)  # an exception fails the test


def test_every_key_exists_on_the_keyboard():
    used = {key for name, (keys, _) in KEY_ACTIONS.items() if name != "select_line" for key in keys}
    assert {k.lower() for k in used} <= set(pyautogui.KEYBOARD_KEYS)


def test_every_handler_flag_exists():
    assert all(hasattr(ParseResult(), flag) for flag, _ in HANDLERS)
