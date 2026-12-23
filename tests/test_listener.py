import pytest
import speech_recognition as sr

import listener as listener_module
from listener import Listener, interpret_yes_no
from transcript import clean_transcript, collapse_repeats


@pytest.mark.parametrize("reply, expected", [
    ("yes", True), ("Yes.", True), ("okay go ahead", True), ("confirm", True),
    ("no", False), ("no, don't do it", False), ("no don’t do it", False), ("i am not sure", False),
    ("please don't confirm", False), ("cancel", False), ("stop", False),
    ("that book", None), ("yesterday", None), ("i know", None), ("", None), (None, None),
])
def test_yes_no(reply, expected):
    assert interpret_yes_no(reply) is expected


@pytest.mark.parametrize("raw, expected", [
    ("Open Notepad. Open Notepad.", "open notepad."),
    ("volume volume volume", "volume"),
    ("type ha ha ha", "type ha ha ha"),
    ("bye bye", "bye bye"), ("new york new jersey", "new york new jersey"),
    ("Thanks for watching!", None), (" . ", None), ("", None), (None, None),
])
def test_clean_transcript(raw, expected):
    assert clean_transcript(raw) == expected


def test_collapse_keeps_normal_text():
    assert collapse_repeats("how are you") == "how are you"


class FakeMic:
    def __init__(self, error=None):
        self.error = error

    def __enter__(self):
        if self.error:
            raise self.error
        return self

    def __exit__(self, *_):
        return False


class FakeEngine:
    def __init__(self, text):
        self.text, self.calls = text, 0

    def is_available(self):
        return True

    def transcribe(self, audio):
        self.calls += 1
        return self.text


@pytest.fixture
def make(monkeypatch):
    def factory(text, mic=None):
        monkeypatch.setattr(listener_module.sr, "Microphone", lambda: mic or FakeMic())
        subject = Listener()
        subject._engine = FakeEngine(text)
        monkeypatch.setattr(subject.recogniser, "listen", lambda *a, **k: "audio")
        monkeypatch.setattr(subject.recogniser, "recognize_google",
                            lambda *a: pytest.fail("audio was sent to the cloud"))
        return subject
    return factory


def test_one_recording_is_transcribed_once(make):
    subject = make("Open Notepad")
    assert subject.listen() == "open notepad"
    assert subject._engine.calls == 1


def test_unclear_audio_is_never_sent_to_google(make):
    assert make(None).listen() is None


def test_unplugged_microphone_backs_off_and_recovers(make, monkeypatch):
    # speech_recognition raises exactly this when the device is gone.
    broken = FakeMic(AttributeError("'NoneType' object has no attribute 'close'"))
    subject = make("hello", broken)
    delays = []
    monkeypatch.setattr(listener_module.time, "sleep", delays.append)
    for _ in range(8):
        assert subject.listen() is None
    assert delays[:4] == [0.5, 1.0, 2.0, 4.0] and max(delays) == Listener._MAX_BACKOFF
    assert not subject.mic_ok
    subject.mic = FakeMic()
    assert subject.listen() == "hello" and subject.mic_ok


def test_silence_returns_none(make, monkeypatch):
    subject = make("x")

    def silent(*a, **k):
        raise sr.WaitTimeoutError()
    monkeypatch.setattr(subject.recogniser, "listen", silent)
    assert subject.listen() is None
