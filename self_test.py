"""
VARNA - Self test.

VARNA.exe --self-test checks the parts that break when packaging goes wrong,
without a microphone or speakers: bundled files, the command parser and real
speech recognition on synthesised speech. Results go to the log file and the
exit code is 0 on success.
"""

import tempfile
from pathlib import Path

from utils.logger import get_logger
from utils.paths import resource_path

log = get_logger(__name__)


def _check_files() -> str:
    for name in ("commands.json", "config.json", "assets/varna_logo.png"):
        if not resource_path(*name.split("/")).is_file():
            raise FileNotFoundError(name)
    return "bundled files present"


def _check_parser() -> str:
    from parser import Parser
    parser = Parser()
    if not parser.parse("open notepad").is_window:
        raise RuntimeError("'open notepad' is not understood")
    if not parser.parse("power off").needs_confirmation:
        raise RuntimeError("'power off' is not confirmed")
    return f"{len(parser.static)} commands loaded"


def _check_imports() -> str:
    import PIL.ImageGrab  # noqa: F401
    import pyaudio
    import pyautogui  # noqa: F401
    import pygetwindow  # noqa: F401
    import pystray  # noqa: F401
    audio = pyaudio.PyAudio()
    count = audio.get_device_count()
    audio.terminate()
    return f"audio library works ({count} devices)"


def _check_speech() -> str:
    import pythoncom
    import speech_recognition as sr
    import win32com.client

    from stt_engine import WhisperEngine, find_local_model
    if find_local_model("base") is None:
        raise FileNotFoundError("speech model")

    pythoncom.CoInitialize()
    with tempfile.TemporaryDirectory() as folder:
        path = str(Path(folder) / "speech.wav")
        stream = win32com.client.Dispatch("SAPI.SpFileStream")
        stream.Format.Type = 22  # 22 kHz, 16 bit, mono
        stream.Open(path, 3)
        voice = win32com.client.Dispatch("SAPI.SpVoice")
        voice.AudioOutputStream = stream
        voice.Speak("open notepad")
        stream.Close()
        with sr.AudioFile(path) as source:
            audio = sr.Recognizer().record(source)
    text = WhisperEngine(model_name="base").transcribe(audio) or ""
    if text.count("notepad") != 1:
        raise RuntimeError(f"'open notepad' was heard as '{text}'")
    return f"heard '{text}'"


def run_self_test() -> int:
    failures = 0
    for check in (_check_files, _check_parser, _check_imports, _check_speech):
        name = check.__name__.removeprefix("_check_")
        try:
            log.info("SELF-TEST %s: OK, %s", name, check())
        except Exception as exc:
            failures += 1
            log.error("SELF-TEST %s: FAILED, %s", name, exc, exc_info=True)
    log.info("SELF-TEST %s", "PASSED" if not failures else f"FAILED ({failures})")
    return 1 if failures else 0
