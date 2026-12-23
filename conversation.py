"""
VARNA - Questions VARNA answers directly, such as the time or the battery level.
"""

import datetime
import getpass
import platform

import psutil

from transcript import strip_edges
from utils.logger import get_logger

log = get_logger(__name__)

_TIME_TRIGGERS = frozenset({
    "what time is it", "what time", "what is the time", "current time",
    "show time", "tell me time", "tell me the time", "time",
    "show me the time", "tell the time", "what's the time",
    "time please", "whats the time",
})
_DATE_TRIGGERS = frozenset({
    "what date is it", "what is the date", "current date", "today's date",
    "tell me date", "tell me the date", "show date", "date",
    "what is today", "what day is it", "today", "show me the date",
    "what's the date", "whats the date", "what day is today",
})
_DAY_TRIGGERS = frozenset({"what day", "which day", "what day of the week"})
DATETIME_TRIGGERS = frozenset({
    "date and time", "time and date", "what is the date and time",
    "tell me date and time", "show date and time",
})
_BATTERY_TRIGGERS = frozenset({
    "battery", "battery level", "battery status", "check battery",
    "how much battery", "battery percentage", "battery life",
    "how much charge", "charge level", "power level",
})
_HOSTNAME_TRIGGERS = frozenset({
    "my hostname", "what is my hostname", "computer name",
    "what is my computer name", "my computer name", "pc name",
})
_USERNAME_TRIGGERS = frozenset({
    "my username", "who am i", "what is my username",
    "logged in user", "which user", "my user",
})
_GREETING_TRIGGERS = frozenset({
    "hello", "hi", "hey", "good morning", "good afternoon",
    "good evening", "hey varna", "hello varna", "hi varna",
})
_HOW_ARE_YOU_TRIGGERS = frozenset({
    "how are you", "how are you doing", "what's up", "whats up",
    "how do you do", "how is it going",
})
_THANKS_TRIGGERS = frozenset({
    "thank you", "thanks", "thanks varna", "thank you varna",
    "thank you so much", "thanks a lot",
})
_CAPABILITY_TRIGGERS = frozenset({
    "what can you do", "what do you do", "your capabilities",
    "what are your features",
})
_IDENTITY_TRIGGERS = frozenset({
    "who are you", "what is your name", "what's your name",
    "your name", "introduce yourself",
})


def handle_conversational(text: str, speaker, tray) -> bool:
    """
    Handle conversational/informational queries that VARNA should SPEAK
    directly instead of running in a terminal. Returns True if handled.
    """
    t = strip_edges(text)

    # --- Time queries ---
    if t in _TIME_TRIGGERS:
        now = datetime.datetime.now()
        spoken_time = now.strftime("%I:%M %p").lstrip("0")
        speaker.say(f"The current time is {spoken_time}.")
        tray.update_result(f"{spoken_time}")
        log.info("Conversational: time → %s", spoken_time)
        return True

    # --- Date queries ---
    if t in _DATE_TRIGGERS:
        now = datetime.datetime.now()
        spoken_date = now.strftime("%A, %B %d, %Y")
        speaker.say(f"Today is {spoken_date}.")
        tray.update_result(f"{spoken_date}")
        log.info("Conversational: date → %s", spoken_date)
        return True

    # --- Day of week ---
    if t in _DAY_TRIGGERS:
        day = datetime.datetime.now().strftime("%A")
        speaker.say(f"Today is {day}.")
        tray.update_result(f"{day}")
        return True

    # --- Date and Time combined ---
    if t in DATETIME_TRIGGERS:
        now = datetime.datetime.now()
        spoken = f"It's {now.strftime('%I:%M %p').lstrip('0')} on {now.strftime('%A, %B %d, %Y')}."
        speaker.say(spoken)
        tray.update_result(f"{now.strftime('%I:%M %p - %b %d')}")
        return True

    # --- Battery ---
    if t in _BATTERY_TRIGGERS:
        try:
            bat = psutil.sensors_battery()
            if bat:
                pct = bat.percent
                plugged = "and charging" if bat.power_plugged else "on battery"
                speaker.say(f"Battery is at {pct} percent, {plugged}.")
                tray.update_result(f"Battery: {pct}% {plugged}")
            else:
                speaker.say("I couldn't read the battery status. You might be on a desktop.")
                tray.update_result("Battery: N/A")
        except Exception:
            speaker.say("Battery information is not available.")
        return True

    # --- Hostname / Computer name ---
    if t in _HOSTNAME_TRIGGERS:
        name = platform.node()
        speaker.say(f"Your computer name is {name}.")
        tray.update_result(f"Host: {name}")
        return True

    # --- Username ---
    if t in _USERNAME_TRIGGERS:
        user = getpass.getuser()
        speaker.say(f"You are logged in as {user}.")
        tray.update_result(f"User: {user}")
        return True

    # --- Greetings ---
    if t in _GREETING_TRIGGERS:
        hour = datetime.datetime.now().hour
        if hour < 12:
            greeting = "Good morning"
        elif hour < 17:
            greeting = "Good afternoon"
        else:
            greeting = "Good evening"
        speaker.say(f"{greeting}! How can I help you?")
        tray.update_result(f"{greeting}")
        return True

    # --- How are you ---
    if t in _HOW_ARE_YOU_TRIGGERS:
        speaker.say("I'm doing great, thank you! Ready for your commands.")
        tray.update_result("Doing great")
        return True

    # --- Thank you ---
    if t in _THANKS_TRIGGERS:
        speaker.say("You're welcome! Let me know if you need anything else.")
        tray.update_result("Welcome")
        return True

    # --- What can you do ---
    if t in _CAPABILITY_TRIGGERS:
        speaker.say("I can open apps, search the web, manage windows, type text, "
                     "tell you the time and date, check battery, control media, "
                     "and much more. Just say a command!")
        tray.update_result("Capabilities")
        return True

    # --- Who are you ---
    if t in _IDENTITY_TRIGGERS:
        speaker.say("I am VARNA, your Voice Activated Resource and Navigation Assistant.")
        tray.update_result("VARNA")
        return True

    return False
