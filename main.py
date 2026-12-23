"""
VARNA - Voice-Activated Resource & Navigation Assistant

Entry point: starts the components and runs the listening loop.
"""

import ctypes
import logging
import os
import sys
import threading
import time

from app_manager import AppManager
from assistant import handle_phrase
from context import SessionContext
from executor import Executor
from listener import Listener
from macros import MacroManager
from monitor import ProcessMonitor
from parser import Parser
from services import Services
from single_instance import SingleInstance
from speaker import Speaker
from tray import TrayUI
from utils.config import section
from utils.logger import get_logger
from version import __version__ as VERSION
from window_manager import WindowManager, set_app_manager

log = get_logger("VARNA")


def _notify_user(message: str) -> None:
    """Show a message even without a console (the packaged app has none)."""
    print(message)
    if getattr(sys, "frozen", False):
        ctypes.windll.user32.MessageBoxW(None, message, "VARNA", 0x40 | 0x10000)


class Shutdown:
    """One place to request and wait for the end of the program."""

    # The microphone may be mid-phrase when Exit is clicked. Past this many
    # seconds the process is ended, so no invisible copy keeps listening.
    GRACE_SECONDS = 4.0

    def __init__(self):
        self._event = threading.Event()

    @property
    def requested(self) -> bool:
        return self._event.is_set()

    def request(self) -> None:
        if self._event.is_set():
            return
        self._event.set()
        timer = threading.Timer(self.GRACE_SECONDS, self._force_exit)
        timer.daemon = True
        timer.start()

    @staticmethod
    def _force_exit() -> None:
        log.info("VARNA v%s ended while waiting for the microphone.", VERSION)
        logging.shutdown()
        os._exit(0)


def main() -> int:
    """Run VARNA. Returns the process exit code."""
    if "--version" in sys.argv[1:]:
        print(f"VARNA {VERSION}")
        return 0
    if "--self-test" in sys.argv[1:]:
        from self_test import run_self_test
        return run_self_test()

    instance = SingleInstance()
    if not instance.acquire():
        log.warning("Another VARNA is already running, exiting.")
        _notify_user("VARNA is already running. Look for the sunflower at the "
                     "bottom right of your screen or in the system tray.")
        return 0
    try:
        return _run()
    finally:
        instance.release()


def _run() -> int:
    log.info("VARNA v%s starting up", VERSION)

    shutdown = Shutdown()
    paused = threading.Event()
    tray = TrayUI(on_exit=shutdown.request, paused=paused)

    try:
        tray.start()
        tray.update_status("Starting ...")
        speaker, listener = Speaker(), Listener()
        app_mgr = AppManager(auto_scan=True)
        set_app_manager(app_mgr)
        app = Services(parser=Parser(), executor=Executor(), context=SessionContext(),
                       monitor=ProcessMonitor(speaker=speaker), macros=MacroManager(),
                       win_mgr=WindowManager(), app_mgr=app_mgr, speaker=speaker,
                       tray=tray, listener=listener, paused=paused)
    except Exception as exc:
        log.critical("Initialisation failed: %s", exc, exc_info=True)
        tray.stop()
        _notify_user(f"VARNA could not start.\n\n{exc}")
        return 1

    # Load the speech model now, so the first command is not lost to it.
    tray.update_status("Loading speech model ...")
    if not listener.can_transcribe:
        tray.stop()
        speaker.shutdown()
        _notify_user("VARNA could not load its speech model. The first start needs an "
                     "internet connection to download it. Please connect and try again.")
        return 1

    tray.update_status("Calibrating ...")
    speaker.say("Calibrating microphone. Please wait.")
    listener.calibrate(duration=1.5)
    speaker.greet()
    listener.mute(1.0)
    tray.update_result("Ready")

    log.info("Entering main loop.")
    print(f"\nVARNA v{VERSION} is listening. Say a command (or 'exit' to quit).\n")

    config = section("listener")
    timeout = config.get("timeout", 7)
    phrase_limit = config.get("phrase_time_limit", 12)

    while not shutdown.requested:
        if paused.is_set():
            tray.update_status("Paused")
            time.sleep(0.3)
            continue
        tray.update_status("Listening ..." if listener.mic_ok else "Microphone unavailable")
        text = listener.listen(timeout=timeout, phrase_time_limit=phrase_limit)
        if not text or shutdown.requested or paused.is_set():
            continue

        tray.update_status("Processing ...")
        tray.update_speech(text)
        if handle_phrase(text, app):
            speaker.goodbye()
            break
        # Don't let the end of VARNA's own reply trigger the next command.
        listener.mute(0.8)

    # Anything still blocking below must not keep the process alive.
    shutdown.request()
    if app.monitor.is_running:
        app.monitor.stop()
    tray.stop()
    speaker.shutdown()
    log.info("VARNA v%s shut down cleanly.", VERSION)
    return 0


if __name__ == "__main__":
    sys.exit(main())
