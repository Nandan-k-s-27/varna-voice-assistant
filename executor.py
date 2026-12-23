"""
VARNA - Safe PowerShell Executor
Runs ONLY whitelisted commands via subprocess.
Never accepts raw user text — all input must pass through the Parser first.

Supports:
  - Single command execution (v1.0 compatible)
  - Sequential chain execution (v1.1)
  - Robust app-launch fallback (v2.4): tries PATH → common install dirs
"""

import re
import subprocess

from utils.logger import get_logger

log = get_logger(__name__)

# Map of well-known exe names → common absolute paths (prioritised lookup)
_KNOWN_PATHS: dict[str, list[str]] = {
    "chrome": [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ],
    "firefox": [
        r"C:\Program Files\Mozilla Firefox\firefox.exe",
        r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe",
    ],
    "msedge": [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ],
    "code": [
        r"C:\Users\{username}\AppData\Local\Programs\Microsoft VS Code\Code.exe",
        r"C:\Program Files\Microsoft VS Code\Code.exe",
    ],
    "spotify": [
        r"C:\Users\{username}\AppData\Roaming\Spotify\Spotify.exe",
    ],
    "steam": [
        r"C:\Program Files (x86)\Steam\steam.exe",
        r"C:\Program Files\Steam\steam.exe",
    ],
    "slack": [
        r"C:\Users\{username}\AppData\Local\slack\slack.exe",
    ],
    "zoom": [
        r"C:\Users\{username}\AppData\Roaming\Zoom\bin\Zoom.exe",
    ],
    "teams": [
        r"C:\Program Files\Microsoft\Teams\current\Teams.exe",
    ],
    "vlc": [
        r"C:\Program Files\VideoLAN\VLC\vlc.exe",
        r"C:\Program Files (x86)\VideoLAN\VLC\vlc.exe",
    ],
    "winrar": [
        r"C:\Program Files\WinRAR\WinRAR.exe",
        r"C:\Program Files (x86)\WinRAR\WinRAR.exe",
    ],
    "7zip": [
        r"C:\Program Files\7-Zip\7zFM.exe",
        r"C:\Program Files (x86)\7-Zip\7zFM.exe",
    ],
    "obs": [
        r"C:\Program Files\obs-studio\bin\64bit\obs64.exe",
    ],
}

# A command that is one plain Start-Process call: exe name, then its arguments.
_START_PROCESS_RE = re.compile(
    r"^\s*Start-Process\s+(?:-FilePath\s+)?"
    r"(?P<quote>['\"]?)(?P<app>[A-Za-z0-9_\-]+)(?:\.exe)?(?P=quote)"
    r"(?P<args>\s+[^;|\n]*)?$",
    re.IGNORECASE,
)


def _build_robust_launch(command: str) -> str:
    """
    Make a Start-Process command also try the app's usual install folders.

    The original command runs first. Only if Windows cannot find the app are
    the known locations tried, with the same arguments, and at most one
    launch succeeds.
    """
    m = _START_PROCESS_RE.match(command)
    if not m:
        return command
    app = m.group("app").lower()
    known = _KNOWN_PATHS.get(app)
    if not known:
        return command

    args = (m.group("args") or "").strip()
    paths = ", ".join(f"'{p}'" for p in known)
    return (
        f"try {{ Start-Process {app} {args} -ErrorAction Stop }} catch {{ "
        f"$exe = @({paths}) | ForEach-Object {{ $_.Replace('{{username}}', $env:USERNAME) }} | "
        f"Where-Object {{ Test-Path $_ }} | Select-Object -First 1; "
        f"if ($exe) {{ Start-Process $exe {args} -ErrorAction Stop }} "
        f"else {{ throw 'Could not find {app} on this computer.' }} }}"
    )


class Executor:
    """Executes validated PowerShell commands safely."""

    @staticmethod
    def run(command: str) -> tuple[bool, str]:
        """
        Execute a single PowerShell command.

        Args:
            command: The PowerShell command string (already validated by Parser).

        Returns:
            (success: bool, output_or_error: str)
        """
        if not command:
            log.warning("Empty command — skipping execution.")
            return False, "No command provided."

        # Upgrade bare Start-Process commands to use fallback path resolution
        command = _build_robust_launch(command)

        log.info("Executing: %s", command[:200])

        try:
            result = subprocess.run(
                ["powershell", "-NoProfile", "-Command", command],
                capture_output=True,
                text=True,
                errors="replace",
                timeout=30,          # prevent runaway commands
                creationflags=subprocess.CREATE_NO_WINDOW,  # no popup window
            )

            stdout = result.stdout.strip()
            stderr = result.stderr.strip()

            if result.returncode == 0:
                log.info("Command succeeded. Output: %s", stdout[:200] if stdout else "(none)")
                return True, stdout if stdout else "Command executed successfully."
            else:
                log.warning("Command returned code %d. Stderr: %s", result.returncode, stderr[:200])
                return False, stderr if stderr else f"Command failed (exit code {result.returncode})."

        except subprocess.TimeoutExpired:
            log.error("Command timed out after 30 s: %s", command)
            return False, "Command timed out."
        except FileNotFoundError:
            log.error("PowerShell not found on this system.")
            return False, "PowerShell is not available on this system."
        except Exception as exc:
            log.error("Unexpected execution error: %s", exc)
            return False, str(exc)

    # ------------------------------------------------------------------ #
    @staticmethod
    def run_chain(commands: list[str]) -> tuple[bool, str]:
        """
        Execute a sequence of PowerShell commands one by one.

        Stops on the first failure and reports which step failed.
        Collects output from all successful steps.

        Args:
            commands: List of PowerShell command strings (already validated).

        Returns:
            (all_succeeded: bool, combined_output_or_error: str)
        """
        if not commands:
            log.warning("Empty chain — skipping execution.")
            return False, "No commands provided."

        log.info("Executing chain of %d steps.", len(commands))
        all_output: list[str] = []

        for i, cmd in enumerate(commands, start=1):
            log.info("  Chain step %d/%d: %s", i, len(commands), cmd)

            success, output = Executor.run(cmd)

            if success:
                if output and output != "Command executed successfully.":
                    all_output.append(f"[Step {i}] {output}")
                log.info("  Step %d succeeded.", i)
            else:
                error_msg = f"Chain failed at step {i}/{len(commands)}: {output}"
                log.warning(error_msg)
                return False, error_msg

        combined = "\n".join(all_output) if all_output else "All steps completed successfully."
        log.info("Chain completed successfully (%d steps).", len(commands))
        return True, combined
