"""
VARNA - The components a command may need, passed around as one object.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field

from app_manager import AppManager
from context import SessionContext
from executor import Executor
from listener import Listener
from macros import MacroManager
from monitor import ProcessMonitor
from parser import Parser
from speaker import Speaker
from tray import TrayUI
from window_manager import WindowManager


@dataclass
class Services:
    parser: Parser
    executor: Executor
    context: SessionContext
    monitor: ProcessMonitor
    macros: MacroManager | None     # None while a macro runs, so macros cannot nest
    win_mgr: WindowManager
    app_mgr: AppManager
    speaker: Speaker
    tray: TrayUI
    listener: Listener
    paused: threading.Event = field(default_factory=threading.Event)
    awake_until: float = 0.0        # after "Varna", no wake word is needed until then

    def reply(self, spoken: str, shown: str | None = None) -> None:
        """Say something and show it (or a shorter version) in the panel."""
        self.speaker.say(spoken)
        self.tray.update_result(shown or spoken)
