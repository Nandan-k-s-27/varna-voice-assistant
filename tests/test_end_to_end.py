"""
The complete assistant on a simulated microphone.

Synthesised speech is streamed through the real listener, Whisper, the parser
and the main loop. Only the last step (keyboard, launching, PowerShell) is
replaced, so nothing happens on the PC running the tests.
"""

import audioop
import time
from unittest.mock import MagicMock

import pytest
import speech_recognition as sr

import actions
import listener as listener_module
import main
from stt_engine import find_local_model
from tests.test_speech_pipeline import speak_to_audio

pytestmark = pytest.mark.skipif(find_local_model("base") is None, reason="Whisper base model not downloaded")

RATE = 16000


class StreamMicrophone(sr.AudioSource):
    """Plays one phrase per listen() call, surrounded by silence."""

    def __init__(self, recordings):
        self.recordings = recordings
        self.on_finished = None
        self.SAMPLE_RATE, self.SAMPLE_WIDTH, self.CHUNK = RATE, 2, 1024
        self.stream, self.data, self.opened = None, b"", 0

    def __enter__(self):
        self.opened += 1
        # The first use is the calibration, which hears an empty room.
        index = self.opened - 2
        if index > len(self.recordings) and self.on_finished:
            self.on_finished()  # "goodbye" was not understood: end, don't wait forever
        speech = self.recordings[index] if 0 <= index < len(self.recordings) else b""
        self.data = b"\x00\x00" * (RATE // 2) + speech + b"\x00\x00" * (RATE * 3)
        self.stream = self
        return self

    def __exit__(self, *_):
        self.stream = None

    def read(self, frames):
        chunk, self.data = self.data[:frames * 2], self.data[frames * 2:]
        return chunk


@pytest.fixture
def run(monkeypatch, tmp_path):
    def start(phrases):
        recordings = []
        for i, phrase in enumerate(phrases):
            audio = speak_to_audio(tmp_path / f"{i}.wav", phrase)
            recordings.append(audioop.ratecv(audio.frame_data, 2, 1, audio.sample_rate, RATE, None)[0])
        monkeypatch.setattr(listener_module.sr, "Microphone", lambda: microphone)
        microphone = StreamMicrophone(recordings)

        fakes = {name: MagicMock() for name in ("speaker", "keyboard", "tray", "executor", "windows")}
        fakes["windows"].smart_open.return_value = ("launched", "Opened")
        monkeypatch.setattr(main, "Speaker", lambda: fakes["speaker"])

        def make_tray(on_exit, paused):
            microphone.on_finished = on_exit
            return fakes["tray"]
        monkeypatch.setattr(main, "TrayUI", make_tray)
        monkeypatch.setattr(main, "Executor", lambda: fakes["executor"])
        monkeypatch.setattr(main, "WindowManager", lambda: fakes["windows"])
        monkeypatch.setattr(main, "AppManager", MagicMock())
        monkeypatch.setattr(actions, "pyautogui", fakes["keyboard"])
        monkeypatch.setattr(main.Shutdown, "GRACE_SECONDS", 3600)  # don't end the test runner
        started = time.monotonic()
        fakes["exit_code"] = main._run()
        fakes["seconds"] = time.monotonic() - started
        return fakes
    return start


def test_each_spoken_command_runs_exactly_once(run):
    result = run(["open notepad", "type how are you", "power off", "no, don't do it", "goodbye"])
    assert result["exit_code"] == 0
    heard = [c.args[0] for c in result["tray"].update_speech.call_args_list]
    assert len(heard) == 4, heard  # the refusal is heard by the confirmation instead
    result["windows"].smart_open.assert_called_once_with("notepad")
    typed = [c.args[0].strip("?. ") for c in result["keyboard"].write.call_args_list]
    assert typed == ["how are you"]
    result["executor"].run.assert_not_called()
    result["speaker"].goodbye.assert_called_once()
