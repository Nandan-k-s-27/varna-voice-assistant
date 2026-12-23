# Changelog

## 2.6.0

### New
- **Say "Varna" first if you like:** "Varna, open Notepad". With `"require_wake_word": true` in the `listener` settings, VARNA ignores everything else.
- **Pause listening** from the sunflower's right-click menu, the tray icon, or by saying "pause listening". The microphone is not used while paused.
- When a command is unclear, VARNA asks "Did you mean ...?" and runs it only after a yes. Risky commands are never suggested.

### Improved
- Better recognition in noisy rooms. VARNA tells the speech engine which words to expect, so "minimize notepad" is no longer heard as "minimize no text". The list is `vocabulary` in the `stt` settings.
- VARNA no longer answers conversations that are not meant for it.

### Fixed
- "Scroll down" hardly moved the page. It now scrolls five steps, and "scroll down a lot" and "a little" work.
- "Minimize this" only shrank a maximized window instead of minimizing it.
- "Type, how are you" works with the comma that Whisper adds.

### Under the hood
- Removed 14 unused modules, unused settings and the `rapidfuzz` dependency.
- `main.py` is split into `assistant.py`, `actions.py`, `conversation.py`, `dictation.py`, `file_search.py`, `key_commands.py` and `services.py`.
- Stricter safety tests, a test that runs every known phrase, and a lint check for every change.

## 2.5.0

### Fixed: commands running twice ([#1](https://github.com/Nandan-k-s-27/varna-voice-assistant/issues/1))
- Two copies of VARNA could run at the same time. Both heard every command, so apps opened twice and typed text came out interleaved ("hello" became "hehlellolo"). Only one copy can run now.
- "Exit" in the tray menu removed the icon but not the assistant, which kept listening for a while and then crashed. It now ends VARNA.
- When Windows refused to focus an app that was already open, VARNA started another copy of it.

### Safety
- "No, don't do it" was understood as yes, because it contains "do it". Any refusal now wins.
- "Power off", "restart computer", "sleep", "empty trash", "permanently delete" and similar phrases ran without asking. Every command of this kind is now confirmed, also inside macros.
- The word "slip" was corrected to "sleep" and suspended the PC.
- Closing an app asks it to close, so it can offer to save. It used to end every process whose name contained the spoken word.

### Privacy
- Audio that the offline engine could not understand was sent to Google. Nothing is sent now unless you turn on `allow_cloud_fallback`.
- The app no longer ships an app list from the developer's PC, which also kept VARNA from finding your own apps.
- Recordings are no longer written to temporary files.

### Improved
- Speech recognition works again on new installs from source. It failed with current versions of the PyAV library.
- The speech model is included in the installer, so the first start works offline.
- Starts about 9 seconds faster from source.
- Searches keep your words: "search recipes from india" no longer searches for "recipes chrome india", and "search salt and pepper" is one search.
- "Exit." works with the full stop that Whisper adds.
- Apps from the Start menu are found.
- VARNA recovers when the microphone is unplugged, and no longer freezes on a PC without sound output.
- Screenshots and folders work when OneDrive has moved the Desktop.
- Dragging the sunflower no longer opens the panel.
- Logs, macros and settings are kept in `%LOCALAPPDATA%\VARNA` and survive updates.
