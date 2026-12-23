"""Real speech recognition on synthesised speech (no microphone needed)."""

import wave

import numpy as np
import pytest
import speech_recognition as sr

from stt_engine import WhisperEngine, find_local_model
from transcript import clean_transcript
from utils.config import section

pytestmark = pytest.mark.skipif(find_local_model("base") is None, reason="Whisper base model not downloaded")


@pytest.fixture(scope="module")
def engine():
    subject = WhisperEngine(model_name="base", vocabulary=", ".join(section("stt")["vocabulary"]))
    assert subject.is_available()
    return subject


def speak_to_audio(path, text):
    import win32com.client
    stream = win32com.client.Dispatch("SAPI.SpFileStream")
    stream.Format.Type = 22  # 22 kHz, 16 bit, mono
    stream.Open(str(path), 3)
    voice = win32com.client.Dispatch("SAPI.SpVoice")
    voice.AudioOutputStream = stream
    voice.Speak(text)
    stream.Close()
    with sr.AudioFile(str(path)) as source:
        return sr.Recognizer().record(source)


@pytest.mark.parametrize("sentence, words", [
    ("open notepad", ["notepad"]),
    ("how are you", ["how", "are", "you"]),
    ("who are you", ["who", "are", "you"]),
    ("type hello world", ["hello", "world"]),
])
def test_speech_is_transcribed_once(engine, tmp_path, sentence, words):
    text = clean_transcript(engine.transcribe(speak_to_audio(tmp_path / "a.wav", sentence)))
    assert text
    for word in words:
        assert text.count(word) == 1, text


def test_silence_gives_nothing(engine, tmp_path):
    path = tmp_path / "silence.wav"
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1), out.setsampwidth(2), out.setframerate(16000)
        out.writeframes(b"\x00\x00" * 32000)
    with sr.AudioFile(str(path)) as source:
        audio = sr.Recognizer().record(source)
    assert clean_transcript(engine.transcribe(audio)) is None


@pytest.mark.parametrize("sentence", [
    "what a lovely day it is", "she went to the market yesterday", "i think we should have dinner now",
])
def test_vocabulary_does_not_bend_conversation_into_commands(engine, tmp_path, sentence):
    heard = engine.transcribe(speak_to_audio(tmp_path / "talk.wav", sentence)) or ""
    words = {w.strip(".,!?").lower() for w in heard.split()}
    assert not words & {"notepad", "chrome", "whatsapp", "minimize", "maximize", "varna"}, heard


def test_vocabulary_helps_in_a_noisy_room(engine, tmp_path):
    """Without the hints this is heard as "minimize no text"."""
    samples = engine._audio_to_samples(speak_to_audio(tmp_path / "noisy.wav", "minimize notepad"))
    noisy = samples + np.random.default_rng(1).normal(0, 0.06, len(samples)).astype(np.float32)
    assert "notepad" in engine._transcribe_samples(noisy).text
