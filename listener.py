"""
VARNA - Speech-to-Text Listener
Captures one phrase at a time from the microphone and transcribes it once.

Audio is transcribed on this PC. It is only ever sent to Google if the user
sets "allow_cloud_fallback" to true in the "stt" section of config.json.
"""

import re
import time

import speech_recognition as sr

from transcript import clean_transcript
from utils.config import section
from utils.logger import get_logger

log = get_logger(__name__)

_YES = ("yes", "yeah", "yep", "confirm", "confirmed", "do it", "go ahead",
        "sure", "okay", "ok", "affirmative", "proceed")
_NO = ("no", "nope", "not", "cancel", "stop", "don't", "dont", "do not", "never",
       "nevermind", "abort", "wait")


def _contains(text: str, phrases) -> bool:
    return any(re.search(rf"\b{re.escape(p)}\b", text) for p in phrases)


def interpret_yes_no(text: str | None) -> bool | None:
    """
    Turn a spoken reply into True, False or None (unclear).

    Whole words only, and any refusal wins: "no, don't do it" is a no.
    """
    if not text:
        return None
    text = text.lower().replace("’", "'")
    if _contains(text, _NO):
        return False
    if _contains(text, _YES):
        return True
    return None


class Listener:
    """Captures microphone audio and returns transcribed text."""

    _MAX_BACKOFF = 15.0

    def __init__(self, energy_threshold: int | None = None,
                 pause_threshold: float | None = None):
        config = section("listener")
        self.recogniser = sr.Recognizer()
        self.recogniser.energy_threshold = (
            config.get("energy_threshold", 300) if energy_threshold is None else energy_threshold)
        self.recogniser.pause_threshold = (
            config.get("pause_threshold", 0.8) if pause_threshold is None else pause_threshold)
        # A dynamic threshold spikes on VARNA's own voice and then misses speech.
        self.recogniser.dynamic_energy_threshold = False

        self.allow_cloud = bool(section("stt").get("allow_cloud_fallback", False))
        self.mic = None
        self._engine = None
        self._muted_until = 0.0
        self._mic_failures = 0

        try:
            self.mic = sr.Microphone()
        except (OSError, AttributeError) as exc:
            log.error("No microphone found: %s", exc)
            raise RuntimeError(
                "Microphone not found. Please connect a microphone and start VARNA again."
            ) from exc

    # ------------------------------------------------------------------ #
    def load_engine(self) -> bool:
        """Load the offline speech engine. Returns False if it is unavailable."""
        if self._engine is None:
            try:
                from stt_engine import get_stt_engine
                self._engine = get_stt_engine()
            except Exception as exc:
                log.error("Offline speech engine failed to start: %s", exc)
                return False
        return self._engine.is_available()

    @property
    def can_transcribe(self) -> bool:
        return self.allow_cloud or self.load_engine()

    @property
    def mic_ok(self) -> bool:
        return self._mic_failures == 0

    # ------------------------------------------------------------------ #
    def mute(self, seconds: float = 1.0) -> None:
        """Ignore the microphone briefly so VARNA does not hear itself."""
        self._muted_until = time.monotonic() + seconds

    def _wait_out_mute(self) -> None:
        remaining = self._muted_until - time.monotonic()
        if remaining > 0:
            time.sleep(remaining)

    def calibrate(self, duration: float = 1.0) -> None:
        """Adjust for ambient noise (run once at startup)."""
        try:
            with self.mic as source:
                self.recogniser.adjust_for_ambient_noise(source, duration=duration)
        except (OSError, AttributeError) as exc:
            log.warning("Calibration skipped, microphone unavailable: %s", exc)
            return
        # In a silent room calibration drops close to zero and then everything
        # counts as speech, so keep a sensible minimum.
        self.recogniser.energy_threshold = max(self.recogniser.energy_threshold, 100)
        log.info("Calibrated. Energy threshold = %d", self.recogniser.energy_threshold)

    # ------------------------------------------------------------------ #
    def _capture(self, timeout: float, phrase_time_limit: float):
        """Record one phrase. Returns None on silence or microphone trouble."""
        self._wait_out_mute()
        try:
            with self.mic as source:
                audio = self.recogniser.listen(
                    source, timeout=timeout, phrase_time_limit=phrase_time_limit)
        except sr.WaitTimeoutError:
            self._mic_failures = 0
            return None
        except (OSError, AttributeError) as exc:
            # speech_recognition raises AttributeError when the device vanished.
            self._recover_microphone(exc)
            return None
        self._mic_failures = 0
        return audio

    def _recover_microphone(self, exc: Exception) -> None:
        """Back off and reopen the default microphone after a device error."""
        self._mic_failures += 1
        delay = min(0.5 * 2 ** (self._mic_failures - 1), self._MAX_BACKOFF)
        if self._mic_failures <= 3 or self._mic_failures % 20 == 0:
            log.error("Microphone unavailable (attempt %d): %s", self._mic_failures, exc)
        time.sleep(delay)
        try:
            self.mic = sr.Microphone()
        except (OSError, AttributeError):
            pass  # still unplugged, try again on the next call

    def _transcribe(self, audio) -> str | None:
        """Transcribe one recording exactly once."""
        raw = None
        if self.load_engine():
            raw = self._engine.transcribe(audio)
        elif self.allow_cloud:
            try:
                raw = self.recogniser.recognize_google(audio)
            except sr.UnknownValueError:
                raw = None
            except sr.RequestError as exc:
                log.error("Google speech error: %s", exc)
        text = clean_transcript(raw)
        if raw and raw != text:
            log.info("Transcript cleaned: %r -> %r", raw, text)
        return text

    # ------------------------------------------------------------------ #
    def listen(self, timeout: float = 5, phrase_time_limit: float = 8) -> str | None:
        """Listen for one phrase and return it in lowercase, or None."""
        try:
            audio = self._capture(timeout, phrase_time_limit)
            if audio is None:
                return None
            text = self._transcribe(audio)
        except Exception as exc:
            log.error("Unexpected listener error: %s", exc, exc_info=True)
            time.sleep(0.5)
            return None
        if text:
            log.info('Recognised: "%s"', text)
        return text

    def ask_yes_no(self, timeout: float = 6, phrase_time_limit: float = 5) -> bool | None:
        """
        Listen for a confirmation.

        Returns True for yes, False for no, None for silence or anything else.
        """
        # Don't let the end of "Confirm?" from the speakers answer the question.
        self.mute(0.5)
        reply = self.listen(timeout=timeout, phrase_time_limit=phrase_time_limit)
        answer = interpret_yes_no(reply)
        log.info("Confirmation: %r -> %s", reply, answer)
        return answer
