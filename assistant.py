"""
VARNA - Decides what to do with a recognised phrase.

phrase -> wake word -> split at "and" -> parse -> confirm if risky -> action
"""

import re
import time
from dataclasses import replace

from actions import HANDLERS, search_in_tab
from conversation import DATETIME_TRIGGERS, handle_conversational
from parser import ParseResult
from services import Services
from transcript import split_wake_word, strip_edges
from utils.config import load_config, section
from utils.logger import get_logger

log = get_logger(__name__)

EXIT_PHRASES = frozenset({
    "exit", "quit", "stop", "goodbye", "bye", "shut up", "stop listening",
    "that's all", "i'm done", "go to sleep", "shut down", "close varna",
})
PAUSE_PHRASES = frozenset({"pause listening", "pause varna"})
HELP_PHRASES = frozenset({
    "help", "list commands", "what commands do you have", "show commands", "commands",
})
DEVELOPER_HELP_PHRASES = frozenset({"developer commands", "dev commands", "dev help"})

_AWAKE_SECONDS = 10.0

_JOINER = re.compile(r",?\s+(?:and then|and|then)\s+")
_COMMAND_START = re.compile(
    r"^(?:please\s+)?(?:open|launch|start|run|close|quit|kill|exit|search|google|look up|"
    r"find|type|write|send|just type|switch|minimi[sz]e|maximi[sz]e|restore|scroll|go|"
    r"press|hit|play|pause|next|previous|new|reopen|refresh|reload|copy|paste|cut|undo|"
    r"redo|save|select|delete|take|screenshot|mute|unmute|volume|increase|decrease|turn|"
    r"show|hide|read|lock|zoom|snap|monitor|check|tell|what|scan|list|page|enter|submit)\b"
)


def handle_phrase(text: str, app: Services) -> bool:
    """Act on one recognised phrase. Returns True if VARNA should exit."""
    text, addressed = split_wake_word(text, load_config().get("wake_words", ()))
    if addressed and not text:
        app.awake_until = time.monotonic() + _AWAKE_SECONDS
        app.reply("Yes?")
        return False
    awake = addressed or time.monotonic() < app.awake_until
    if section("listener").get("require_wake_word", False) and not awake:
        app.tray.update_result("Ignored: say 'Varna' first")
        return False
    app.awake_until = 0.0

    # Speech engines add punctuation: "Exit." has to work like "exit".
    bare = strip_edges(text)
    if bare in EXIT_PHRASES:
        app.tray.update_result("Shutting down ...")
        return True
    if bare in PAUSE_PHRASES:
        app.paused.set()
        app.reply("Paused. Right-click the sunflower to resume.", "Paused")
        return False
    if bare in HELP_PHRASES:
        app.reply(f"I can do things like: {', '.join(app.parser.list_commands()[:10])}, and more.", "Help")
        return False
    if bare in DEVELOPER_HELP_PHRASES:
        app.reply(f"Developer commands include: {', '.join(app.parser.list_developer_commands()[:8])}.", "Help")
        return False

    parts = [text] if app.macros and app.macros.has(bare) else split_commands(text)
    if len(parts) > 1:
        log.info("Several commands: %s", parts)
        app.speaker.say(f"Running {len(parts)} commands.")
    for i, part in enumerate(parts):
        if i:
            time.sleep(0.8)  # let the previous window open and take focus
        try:
            process_command(part, app, addressed=awake)
        except Exception as exc:
            log.error("Error processing '%s': %s", part, exc, exc_info=True)
            app.reply("Sorry, something went wrong. Please try again.", f"Error: {type(exc).__name__}")
            break
    return False


def split_commands(text: str) -> list[str]:
    """
    Split "open edge and search react" into separate commands.

    Splits only where the next words start a command, so "search salt and
    pepper" stays whole. Text after type/write/send is never split.
    """
    text = text.strip()
    if (re.match(r"^(?:whenever|when) i say\b|^(?:create|save) macro\b", text)
            or strip_edges(text) in DATETIME_TRIGGERS):
        return [text]

    parts: list[str] = []
    start = 0
    for joiner in _JOINER.finditer(text):
        current = text[start:joiner.start()].strip()
        if re.match(r"^(?:just )?(?:type|write|send|ask)\b", current):
            break
        if _COMMAND_START.match(current) and _COMMAND_START.match(text[joiner.end():]):
            parts.append(current)
            start = joiner.end()
    parts.append(text[start:].strip())
    return [p for p in parts if p]


def process_command(text: str, app: Services, addressed: bool = False) -> None:
    """Understand and carry out a single command."""
    if handle_conversational(text, app.speaker, app.tray):
        app.context.last_command_text = text
        return

    result = app.parser.parse(text, context=app.context, macro_manager=app.macros)
    if result.safety_blocked:
        log.warning("Safety blocked: %s (%s)", text, result.safety_reason)
        app.reply(result.voice_response or f"I couldn't match '{text}' confidently.", f"Blocked: {text}")
        return
    if not result.matched:
        _not_understood(text, app, addressed)
        return
    if result.is_repeat:
        if app.context.last_command_text:
            app.speaker.say("Repeating.")
            process_command(app.context.last_command_text, app)
        else:
            app.reply("Nothing to repeat yet.")
        return
    # One confirmation, ahead of every action below.
    if result.needs_confirmation and not _confirm(result, app):
        return

    log.info("Command: %s (confidence=%.2f, method=%s)",
             result.matched_key, result.match_confidence, result.match_method)
    app.tray.update_command(result.matched_key)
    app.context.last_command_text = text

    if result.is_info:
        app.reply(result.info_text or "No information available.", "Info")
        return
    if result.is_macro:
        _use_macro(result, app)
        return
    for flag, handler in HANDLERS:
        if getattr(result, flag):
            handler(result, app)
            return
    if result.is_in_tab_search and search_in_tab(result.search_query, app):
        app.context.update_after_command(result.matched_key)
        return
    _run_powershell(result, app)


def _not_understood(text: str, app: Services, addressed: bool) -> None:
    """
    Offer the closest command, or ask to repeat.

    Speech that was clearly not meant for VARNA only shows in the panel:
    answering every conversation in the room would be a nuisance.
    """
    if not addressed and not _COMMAND_START.match(text):
        app.tray.update_result(f"Not a command: {text[:40]}")
        return
    suggestion = app.parser.suggest(text)
    if suggestion:
        app.reply(f"Did you mean {suggestion}?")
        if app.listener.ask_yes_no(timeout=6) is True:
            process_command(suggestion, app)
        else:
            app.tray.update_result("Cancelled")
        return
    app.reply("I didn't catch that. Could you repeat the command?", f"Unknown: {text}")


def _confirm(result: ParseResult, app: Services) -> bool:
    """Ask before a risky or uncertain command. Anything but a clear yes is a no."""
    app.reply(result.voice_response or f"Are you sure you want to {result.matched_key}?",
              f"Confirm: {result.matched_key}?")
    answer = app.listener.ask_yes_no(timeout=6)
    if answer is not True:
        app.reply("Cancelled." if answer is False else "No clear answer. Cancelled for safety.", "Cancelled")
    return answer is True


def _use_macro(result: ParseResult, app: Services) -> None:
    macros, name = app.macros, result.macro_name
    if macros is None:
        app.speaker.say("A macro cannot contain macro commands.")
    elif result.macro_action == "list":
        names = macros.list_all()
        app.reply(f"Your macros are: {', '.join(names)}" if names else "No macros saved yet.")
    elif result.macro_action == "record":
        app.reply(macros.record(name, result.macro_steps), f"Recorded: {name}")
    elif result.macro_action == "delete":
        app.reply(macros.delete(name), f"Deleted: {name}")
    elif result.macro_action == "play":
        if not result.macro_steps:
            app.speaker.say(f"Macro {name} has no steps.")
            return
        app.reply(f"Running macro: {name}", f"Playing: {name}")
        without_macros = replace(app, macros=None)
        for step in result.macro_steps:
            process_command(step, without_macros, addressed=True)
            time.sleep(0.5)
        app.reply(f"Macro {name} completed.", "Macro done")


def _run_powershell(result: ParseResult, app: Services) -> None:
    """Run a whitelisted PowerShell command, or a chain of them."""
    if not result.is_voice_reply:
        app.speaker.say(f"Running: {result.matched_key}")
    if result.is_chain:
        success, output = app.executor.run_chain(result.commands)
    else:
        success, output = app.executor.run(result.commands[0])
    if not success:
        app.reply(f"Something went wrong: {output}", "Failed")
        return
    app.context.update_after_command(result.matched_key, result.commands[-1])
    if result.is_voice_reply:
        spoken = ", ".join(line.strip() for line in output.splitlines() if line.strip())
        app.reply(spoken if len(spoken) <= 400 else f"{spoken[:400]} and more.", spoken[:50] or "Done")
    else:
        app.reply("Done.")
