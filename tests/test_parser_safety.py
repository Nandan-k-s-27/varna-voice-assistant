import pytest

import test_safety
from macros import MacroManager
from nlp import TextNormalizer
from parser import Parser


@pytest.fixture(scope="module")
def parser():
    return Parser()


@pytest.mark.parametrize("text", [
    "shutdown", "shutdown computer", "power off", "turn off pc", "switch off computer",
    "restart", "restart computer", "reboot system", "sleep", "hibernate", "log off", "log out",
    "sign out", "empty trash", "delete recycle bin", "clean temp", "clean up", "close all",
    "good night", "clean up system", "kill node", "permanently delete", "force delete",
    "close all tabs", "schedule shutdown at 10 pm",
])
def test_destructive_commands_need_confirmation(parser, text):
    result = parser.parse(text)
    assert result.matched, text
    assert result.needs_confirmation, text


def test_every_destructive_entry_in_commands_json_is_confirmed(parser):
    import re
    risky = re.compile(r"Stop-Computer|Restart-Computer|shutdown /|SetSuspend|Clear-RecycleBin|Remove-Item")
    entries = {**parser.static, **parser.developer, **parser.system}
    entries.update({k: " ".join(v["steps"]) for k, v in parser.chains.items()})
    keys = [k for k, cmd in entries.items() if risky.search(cmd)]
    assert len(keys) > 30
    for key in keys:
        result = parser.parse(key)
        if result.commands and risky.search(" ".join(result.commands)):
            assert result.needs_confirmation, key


@pytest.mark.parametrize("text", ["open notepad", "volume up", "copy", "new tab", "scroll down", "close chrome"])
def test_everyday_commands_are_not_confirmed(parser, text):
    result = parser.parse(text)
    assert result.matched and not result.needs_confirmation


@pytest.mark.parametrize("text", ["slip", "i had a slip", "network mode lung", "sometimes"])
def test_similar_words_never_reach_power_or_chain_commands(parser, text):
    result = parser.parse(text)
    joined = " ".join(result.commands)
    assert "SetSuspendState" not in joined and "Stop-Computer" not in joined
    assert not result.is_chain


def test_close_uses_graceful_close_instead_of_force_kill(parser):
    result = parser.parse("close word")
    assert result.is_dynamic_close and result.close_process == "winword" and not result.commands


@pytest.mark.parametrize("spoken, expected", [
    ("search recipes from india", "search recipes from india"),
    ("search how to tie a tie", "search how to tie a tie"),
    ("can you please open notepad for me", "open notepad"),
    ("hey varna launch crome quickly", "launch chrome"),
    ("open crown", "open chrome"), ("open no pad", "open notepad"),
    ("clothes chrome", "close chrome"), ("open new tab.", "open new tab"),
])
def test_normalizer(spoken, expected):
    assert TextNormalizer.clean(spoken) == expected


def test_macro_trigger_wins_and_survives_cleanup(parser, tmp_path):
    macros = MacroManager(tmp_path / "macros.json")
    recorded = parser.parse("whenever i say start the day do open notepad and open chrome")
    assert recorded.macro_action == "record"
    macros.record(recorded.macro_name, recorded.macro_steps)
    macros.record("start the day", ["open notepad", "open chrome"])
    played = parser.parse("start the day.", macro_manager=MacroManager(tmp_path / "macros.json"))
    assert played.macro_action == "play" and played.macro_steps == ["open notepad", "open chrome"]


@pytest.mark.parametrize("spoken, expected", [("10 pm", "22:00"), ("12 am", "00:00"), ("6:30 am", "06:30"),
                                              ("22:15", "22:15"), ("25 pm", None), ("soon", None)])
def test_time_expressions(parser, spoken, expected):
    assert parser._parse_time_expression(spoken) == expected


@pytest.mark.parametrize("name", ["test_normalizer_punctuation", "test_category_detection", "test_phonetic_safeguard",
                                  "test_cross_category_blocking", "test_confirmation_required", "test_risk_thresholds"])
def test_original_safety_suite(name):
    assert getattr(test_safety, name)()
