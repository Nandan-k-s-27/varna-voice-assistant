"""Real speech recognition on synthesised speech (no microphone needed)."""

import wave

import pytest
import speech_recognition as sr

from stt_engine import WhisperEngine, find_local_model
from transcript import clean_transcript

pytestmark = pytest.mark.skipif(find_local_model("base") is None, reason="Whisper base model not downloaded")


@pytest.fixture(scope="module")
def engine():
    subject = WhisperEngine(model_name="base")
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
