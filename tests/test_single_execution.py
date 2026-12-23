"""Regression tests for issue #1: one spoken command must act exactly once."""

import subprocess
import sys
import threading
import time
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import main
import window_manager
from context import SessionContext
from macros import MacroManager
from parser import Parser
from single_instance import SingleInstance
from tests.conftest import ROOT

HOLDER = """
import sys
sys.path.insert(0, sys.argv[1])
from single_instance import SingleInstance
guard = SingleInstance(sys.argv[2])
sys.stderr.write("yes" if guard.acquire() else "no"); sys.stderr.flush()
sys.stdin.read()
"""


def start_copy(name):
    return subprocess.Popen([sys.executable, "-c", HOLDER, str(ROOT), name], stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def test_second_process_is_refused_until_first_ends():
    name = f"VARNA_test_{uuid.uuid4()}"
    first = start_copy(name)
    try:
        assert first.stderr.read(3) == b"yes"
        second = start_copy(name)
        assert second.communicate(timeout=20)[1] == b"no"
        first.kill()  # even a crash must free the name
        first.wait(timeout=10)
        guard = SingleInstance(name)
        assert guard.acquire()
        guard.release()
    finally:
        first.kill()


def test_main_does_not_start_when_already_running(monkeypatch):
    name = f"VARNA_test_{uuid.uuid4()}"
    holder = SingleInstance(name)
    assert holder.acquire()
    monkeypatch.setattr(main, "SingleInstance", lambda: SingleInstance(name))
    monkeypatch.setattr(main, "_run", lambda: pytest.fail("a second copy started"))
    assert main.main() == 0
    holder.release()


@pytest.fixture
def app(monkeypatch, tmp_path):
    keyboard = MagicMock()
    monkeypatch.setattr(main, "pyautogui", keyboard)
    monkeypatch.setattr(main.time, "sleep", lambda *_: None)
    monkeypatch.setattr(main, "_get_active_app", lambda: "unknown")
    s = SimpleNamespace(
        parser=Parser(), executor=MagicMock(), context=SessionContext(), monitor=MagicMock(),
        macros=MacroManager(tmp_path / "m.json"), win_mgr=MagicMock(), app_mgr=MagicMock(),
        speaker=MagicMock(), tray=MagicMock(), listener=MagicMock())
    s.executor.run.return_value = (True, "")
    s.win_mgr.smart_open.return_value = ("launched", "Opened")
    s.win_mgr.is_browser_active.return_value = None
    s.app_mgr.close.return_value = "Closed"
    s.keyboard = keyboard
    s.say = lambda text: main._handle_phrase(text, s.parser, s.executor, s.context, s.monitor, s.macros,
                                             s.win_mgr, s.app_mgr, s.speaker, s.tray, s.listener)
    return s


def test_open_notepad_opens_once(app):
    app.say("open notepad")
    app.win_mgr.smart_open.assert_called_once_with("notepad")
    app.executor.run.assert_not_called()


@pytest.mark.parametrize("words", ["hello", "how are you", "who are you"])
def test_typing_writes_text_once(app, words):
    app.say(f"type {words}")
    assert [c.args[0] for c in app.keyboard.write.call_args_list] == [words]


@pytest.mark.parametrize("answer, runs", [(True, 1), (False, 0), (None, 0)])
def test_shutdown_only_runs_after_a_clear_yes(app, answer, runs):
    app.listener.ask_yes_no.return_value = answer
    app.say("power off")
    assert app.executor.run.call_count == runs
    assert app.listener.ask_yes_no.call_count == 1


def test_permanent_delete_is_confirmed_before_the_key_press(app):
    app.listener.ask_yes_no.return_value = False
    app.say("permanently delete")
    app.keyboard.hotkey.assert_not_called()


def test_macro_steps_get_the_same_confirmation(app):
    app.macros.record("bed time", ["open notepad", "shutdown"])
    app.listener.ask_yes_no.return_value = False
    app.say("bed time")
    app.win_mgr.smart_open.assert_called_once_with("notepad")
    app.executor.run.assert_not_called()


@pytest.mark.parametrize("phrase", ["exit", "Exit.", "goodbye!", "stop listening."])
def test_exit_works_with_punctuation(app, phrase):
    assert app.say(phrase) is True


@pytest.mark.parametrize("text, parts", [
    ("open edge and search react", ["open edge", "search react"]),
    ("search salt and pepper", ["search salt and pepper"]),
    ("type bread and open butter", ["type bread and open butter"]),
    ("open notepad and then type hello and goodbye", ["open notepad", "type hello and goodbye"]),
    ("whenever i say work do open notepad and open chrome", ["whenever i say work do open notepad and open chrome"]),
    ("date and time", ["date and time"]),
])
def test_split_commands(text, parts):
    assert main._split_commands(text) == parts


class Window:
    title = "Untitled - Notepad"
    isMinimized = False

    def __init__(self, error=None):
        self.error = error

    def activate(self):
        if self.error:
            raise self.error

    def minimize(self):
        pass

    restore = minimize


def test_focus_refusal_does_not_open_a_second_copy(monkeypatch):
    """Windows' 'Error 0' on focus used to fall through and launch another copy."""
    manager = window_manager.WindowManager()
    monkeypatch.setattr(manager, "_find_windows",
                        lambda n: [Window(Exception("Error code from Windows: 0"))])
    monkeypatch.setattr(window_manager.os, "startfile", lambda *a, **k: pytest.fail("launched again"), raising=False)
    assert manager.smart_open("notepad")[0] == "focused"


def test_not_running_launches_once(monkeypatch):
    launched = []
    manager = window_manager.WindowManager()
    monkeypatch.setattr(manager, "_find_windows", lambda n: [])
    monkeypatch.setattr(window_manager.os, "startfile", lambda n, *a, **k: launched.append(n), raising=False)
    assert manager.smart_open("notepad")[0] == "launched"
    assert launched == ["notepad"]


def test_tray_exit_ends_the_program():
    """Exit used to remove only the icon while the assistant kept running."""
    from tray import TrayUI
    asked = threading.Event()
    tray = TrayUI(on_exit=asked.set)
    tray.start()
    deadline = time.time() + 15
    while tray._sv_result is None and tray._thread.is_alive() and time.time() < deadline:
        time.sleep(0.05)
    tray.update_status("working")
    tray._exit_from_tray()
    assert asked.is_set()
    tray.stop()
    assert not tray._thread.is_alive()
    tray.update_status("after exit")  # raised RuntimeError before
