"""The safety gates that keep a misheard phrase from doing something dangerous."""

import pytest

from command_safety import IntentCategory, get_safety_engine
from nlp import TextNormalizer


@pytest.fixture
def engine():
    return get_safety_engine()


@pytest.mark.parametrize("raw, expected", [
    ("open new tab.", "open new tab"),
    ("go to previous page.", "go to previous page"),
    ("click links.", "click links"),
    ("open first link.", "open first link"),
    ("open chrome,", "open chrome"),
    ("search youtube?", "search youtube"),
])
def test_punctuation_is_stripped(raw, expected):
    assert TextNormalizer.clean(raw) == expected


@pytest.mark.parametrize("text, category", [
    ("open chrome", IntentCategory.APP_OPEN),
    ("open new tab", IntentCategory.BROWSER_NAV),
    ("close tab", IntentCategory.BROWSER_NAV),
    ("open first link", IntentCategory.BROWSER_NAV),
    ("click links", IntentCategory.BROWSER_NAV),
    ("go to previous page", IntentCategory.SCROLL),  # page navigation
    ("previous page", IntentCategory.SCROLL),
    ("page down", IntentCategory.SCROLL),
    ("scroll down", IntentCategory.SCROLL),
    ("next song", IntentCategory.MEDIA),
    ("previous song", IntentCategory.MEDIA),
    ("play music", IntentCategory.MEDIA),
    ("shutdown", IntentCategory.SYSTEM),
    ("restart", IntentCategory.SYSTEM),
    ("lock", IntentCategory.SYSTEM),
    ("lock this", IntentCategory.SYSTEM),
    ("close chrome", IntentCategory.APP_CLOSE),
    ("minimize chrome", IntentCategory.WINDOW),
    ("copy text", IntentCategory.FILE_OP),
    ("type hello", IntentCategory.TYPING),
    ("search google", IntentCategory.SEARCH),
])
def test_category_detection(engine, text, category):
    assert engine.detect_category(text) is category


@pytest.mark.parametrize("heard, command, confidence, method", [
    ("page down", "shutdown", 0.65, "fuzzy"),
    ("click links", "lock this", 0.70, "fuzzy"),
    ("open first link", "lock", 0.60, "fuzzy"),
    ("go down", "shutdown", 0.55, "phonetic"),
    ("scroll up", "lock", 0.60, "fuzzy"),
    ("previous page", "previous song", 0.80, "fuzzy"),  # cross-category
    ("open first link", "open microsoft paint", 0.70, "fuzzy"),
    ("click links", "lock this", 0.65, "fuzzy"),
    ("go to previous page", "previous song", 0.72, "fuzzy"),
    ("page down", "power down", 0.75, "fuzzy"),
])
def test_blocked(engine, heard, command, confidence, method):
    assert not engine.evaluate(heard, command, confidence, method).allowed


@pytest.mark.parametrize("heard, command, confidence, method", [
    ("shutdown", "shutdown", 1.0, "exact"),
    ("lock pc", "lock pc", 1.0, "exact"),
    ("restart computer", "restart computer", 1.0, "exact"),  # exact match
    ("open chrome", "open chrome", 1.0, "exact"),
    ("open new tab", "open new tab", 0.95, "fuzzy"),
    ("open chrome", "open chrom", 0.90, "fuzzy"),
    ("new tab", "new tab", 1.0, "exact"),
    ("scroll down", "scroll up", 0.80, "fuzzy"),
])
def test_allowed(engine, heard, command, confidence, method):
    assert engine.evaluate(heard, command, confidence, method).allowed


@pytest.mark.parametrize("command, needed", [
    *[(c, True) for c in ("shutdown", "restart", "log off", "sleep", "hibernate", "permanent delete")],
    *[(c, False) for c in ("open chrome", "new tab", "scroll down", "copy", "paste")],
])
def test_two_step_confirmation(engine, command, needed):
    assert engine.needs_two_step_confirmation(command) is needed


@pytest.mark.parametrize("text, threshold", [
    ("open chrome", 0.65),        # LOW risk
    ("close chrome", 0.80),       # MEDIUM risk
    ("lock this", 0.90),          # HIGH risk
    ("shutdown", 0.90),            # HIGH risk (SYSTEM category; EXACT_ONLY enforced separately)
    ("new tab", 0.65),            # LOW
    ("scroll down", 0.65),        # LOW
    ("delete file", 0.80),        # MEDIUM
])
def test_risk_thresholds(engine, text, threshold):
    assert engine.get_threshold_for_category(engine.detect_category(text)) == pytest.approx(threshold, abs=0.06)
