import threading
import time

from speaker import Speaker, _wpm_to_sapi_rate
from utils.config import _merge, load_config
from version import __version__


def test_say_returns_from_any_thread_even_without_audio_device():
    """pyttsx3 blocked forever on a PC without a sound output."""
    speaker = Speaker(volume=0.0, rate=400)
    started = time.monotonic()
    threads = [threading.Thread(target=speaker.say, args=("test",), daemon=True) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
        assert not t.is_alive()
    speaker.shutdown()
    assert time.monotonic() - started < 25
    speaker.say("after shutdown")  # must not hang


def test_rate_conversion():
    assert _wpm_to_sapi_rate(157) == 0
    assert _wpm_to_sapi_rate(190) == 2
    assert _wpm_to_sapi_rate(10_000) == 10


def test_config():
    assert _merge({"a": {"b": 1, "c": 2}}, {"a": {"b": 3}}) == {"a": {"b": 3, "c": 2}}
    config = load_config()
    assert config["version"] == __version__
    assert config["stt"]["allow_cloud_fallback"] is False
