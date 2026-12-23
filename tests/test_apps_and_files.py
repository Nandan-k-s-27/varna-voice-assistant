import os
import subprocess
import sys
import time

import app_manager
import monitor
from app_manager import AppManager
from executor import Executor, _build_robust_launch
from file_search import find_files


def test_launch_fallback_keeps_arguments():
    command = "Start-Process chrome 'https://www.google.com/search?q=salt+and+pepper'"
    built = _build_robust_launch(command)
    assert built.count("'https://www.google.com/search?q=salt+and+pepper'") == 2
    assert "chrome.exe" in built


def test_other_commands_are_left_alone():
    for command in ("Get-Date", "Start-Process ms-settings:", "Start-Process notepad",
                    "Start-Process chrome; Start-Process slack"):
        assert _build_robust_launch(command) == command


def test_generated_powershell_is_valid():
    """Parse the generated script without running it."""
    script = _build_robust_launch("Start-Process vlc 'C:\\a b.mp4'").replace("'", "''")
    ok, output = Executor.run(f"[void][scriptblock]::Create('{script}'); 'valid'")
    assert ok and output == "valid", output


def make_manager(apps):
    manager = AppManager(auto_scan=False)
    manager.apps = apps
    return manager


def test_close_matches_exact_names_only():
    manager = make_manager({"spotify": {"path": "x", "type": "exe", "exe_name": "Spotify"}})
    assert "spotify" in manager._process_names_for("spotify")
    assert "winword" in manager._process_names_for("word")
    # One misheard letter used to end every process containing it.
    assert manager._process_names_for("e") == {"e"}
    for name in ("explorer", "file explorer", "svchost", "system", "varna"):
        assert not manager._process_names_for(name) & app_manager._PROTECTED_PROCESSES


def test_close_ends_only_the_named_process(tmp_path):
    import shutil
    name = f"varnatest{os.getpid()}"
    exe = tmp_path / f"{name}.exe"
    shutil.copy(os.path.join(os.environ["SystemRoot"], "System32", "ping.exe"), exe)
    target = subprocess.Popen([str(exe), "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL,
                              creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        manager = make_manager({})
        assert manager.close(name[:-1]).endswith("is not running.")
        assert target.poll() is None
        assert manager.close(name).startswith("Closed")
        assert target.wait(timeout=10) is not None
    finally:
        if target.poll() is None:
            target.kill()
        time.sleep(0.2)


def test_monitor_reads_memory():
    name = os.path.basename(sys.executable).removesuffix(".exe")
    assert monitor.ProcessMonitor._get_memory_usage(name) > 1
    assert monitor.ProcessMonitor._get_memory_usage("no_such_process_x") is None


def test_file_search(tmp_path):
    for name in ("Bob's report.pdf", "report.txt", "copy.docx", "main.py"):
        (tmp_path / name).write_text("x")
    old = time.time() - 10 * 86400
    os.utime(tmp_path / "report.txt", (old, old))

    def names(query):
        return sorted(os.path.basename(p) for p in find_files(query, folders=[tmp_path]))

    assert names("bob's report") == ["Bob's report.pdf"]
    assert names("report pdf") == ["Bob's report.pdf"]
    assert names("report") == ["Bob's report.pdf", "report.txt"]
    assert names("report from today") == ["Bob's report.pdf"]
    assert names("copy") == ["copy.docx"]  # "copy" contains "py"
    assert names("") == []


def test_shortcut_scan_finds_apps(tmp_path):
    import win32com.client
    shell = win32com.client.Dispatch("WScript.Shell")
    link = shell.CreateShortcut(str(tmp_path / "My Editor.lnk"))
    link.TargetPath = os.path.join(os.environ["SystemRoot"], "System32", "notepad.exe")
    link.Save()
    apps = {}
    make_manager({})._scan_shortcuts(tmp_path, apps)
    assert apps["my editor"]["exe_name"] == "notepad"
