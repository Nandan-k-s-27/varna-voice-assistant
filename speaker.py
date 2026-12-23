"""
VARNA - Text-to-Speech Module
Offline speech through the Windows speech engine (SAPI 5).

SAPI objects belong to the thread that created them, so one worker thread owns
the voice and every other thread (main loop, process monitor) queues text.
If there is no audio output device, VARNA keeps working silently.
"""

import math
import queue
import threading

import pythoncom
import win32com.client

from utils.config import section
from utils.logger import get_logger

log = get_logger(__name__)

_ASYNC = 1              # SVSFlagsAsync
_PURGE = 2              # SVSFPurgeBeforeSpeak
_NOT_XML = 16           # SVSFIsNotXML: never interpret spoken text as markup
_MAX_SECONDS = 60


def _wpm_to_sapi_rate(wpm: float) -> int:
    """Convert words per minute to SAPI's -10..10 scale (157 wpm is about 0)."""
    return max(-10, min(10, round(math.log(max(wpm, 1) / 156.63, 1.1))))


class Speaker:
    """Speaks text in order on a dedicated thread."""

    def __init__(self, rate: int | None = None, volume: float | None = None,
                 voice_index: int | None = None):
        config = section("tts")
        self.rate = config.get("rate", 190) if rate is None else rate
        self.volume = config.get("volume", 1.0) if volume is None else volume
        self.voice_index = config.get("voice_index", 1) if voice_index is None else voice_index

        self._queue: queue.Queue = queue.Queue()
        self._interrupt = threading.Event()
        self._stop = threading.Event()
        self._speaking = False
        self._thread = threading.Thread(target=self._worker, daemon=True, name="TTS")
        self._thread.start()

    # ------------------------------------------------------------------ #
    def _create_voice(self):
        voice = win32com.client.Dispatch("SAPI.SpVoice")
        voice.Rate = _wpm_to_sapi_rate(self.rate)
        voice.Volume = int(max(0.0, min(1.0, self.volume)) * 100)
        voices = voice.GetVoices()
        if 0 <= self.voice_index < voices.Count:
            voice.Voice = voices.Item(self.voice_index)
        return voice

    def _worker(self) -> None:
        pythoncom.CoInitialize()
        voice = None
        try:
            while not self._stop.is_set():
                try:
                    text, done = self._queue.get(timeout=0.5)
                except queue.Empty:
                    continue
                self._speaking = True
                try:
                    if voice is None:
                        voice = self._create_voice()
                    self._speak(voice, text)
                except Exception as exc:
                    log.warning("Could not speak (no audio output?): %s", exc)
                    voice = None  # retry with a fresh voice next time
                finally:
                    self._speaking = False
                    done.set()
        finally:
            voice = None
            pythoncom.CoUninitialize()

    def _speak(self, voice, text: str) -> None:
        self._interrupt.clear()
        voice.Speak(text, _ASYNC | _NOT_XML)
        for _ in range(_MAX_SECONDS * 20):
            if voice.WaitUntilDone(50):
                return
            if self._interrupt.is_set() or self._stop.is_set():
                break
        voice.Speak("", _ASYNC | _PURGE)

    # ------------------------------------------------------------------ #
    def say(self, text: str) -> None:
        """Speak the text and wait until it has finished."""
        if not text:
            return
        log.info("Speaking: %s", text)
        done = self._enqueue(text)
        # The timeout keeps a stuck audio driver from freezing the assistant.
        if not done.wait(timeout=_MAX_SECONDS + 5):
            log.error("Speech timed out.")

    def say_async(self, text: str) -> None:
        """Queue the text and return immediately."""
        if text:
            self._enqueue(text)

    def _enqueue(self, text: str) -> threading.Event:
        done = threading.Event()
        if self._stop.is_set():
            done.set()
        else:
            self._queue.put((text, done))
        return done

    def clear_queue(self) -> int:
        """Drop everything not spoken yet. Returns the number of items."""
        count = 0
        while True:
            try:
                _, done = self._queue.get_nowait()
            except queue.Empty:
                return count
            done.set()
            count += 1

    def interrupt(self) -> bool:
        """Stop talking right away."""
        if not self._speaking:
            return False
        self.clear_queue()
        self._interrupt.set()
        return True

    def is_speaking(self) -> bool:
        return self._speaking or not self._queue.empty()

    def greet(self) -> None:
        self.say("VARNA online. How can I help you?")

    def goodbye(self) -> None:
        self.say("Goodbye. VARNA shutting down.")

    def shutdown(self) -> None:
        """Stop the worker thread."""
        self._stop.set()
        self.clear_queue()
        self._thread.join(timeout=2.0)
