"""
VARNA - Standalone Debug Script
Run this to troubleshoot hardware or dependency issues.
"""

import sys
import json

from utils.paths import user_data_path

def print_header(text):
    print(f"\n{'='*60}")
    print(f" {text.center(58)} ")
    print(f"{'='*60}")

def check_dependencies():
    print_header("1. Checking Dependencies")
    deps = ["speech_recognition", "faster_whisper", "pyautogui", "psutil", "win32gui", "pythoncom", "PIL", "pystray"]
    missing = []
    for d in deps:
        try:
            __import__(d)
            print(f"✅ {d:20} Installed")
        except ImportError:
            print(f"❌ {d:20} MISSING")
            missing.append(d)
    return missing

def check_mic():
    print_header("2. Checking Microphone")
    try:
        import speech_recognition as sr
        mics = sr.Microphone.list_microphone_names()
        if not mics:
            print("❌ No microphones found!")
            return False
        print(f"✅ {len(mics)} microphones found.")
        print(f"   Default: {mics[0]}")
        return True
    except Exception as e:
        print(f"❌ Mic Error: {e}")
        return False

def check_speech_model():
    print_header("3. Checking Offline Speech Model")
    from stt_engine import find_local_model
    folder = find_local_model("base")
    if folder:
        print(f"✅ Found: {folder}")
        return True
    print("⚠️  Not downloaded yet. The first start needs internet once.")
    return False

def check_app_index():
    print_header("4. Checking App Index (apps.json)")
    cache_path = user_data_path("apps.json")
    if not cache_path.exists():
        print("⚠️  apps.json MISSING - Universal app control will be limited.")
        return False
    try:
        with open(cache_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            print(f"✅ Index found: {len(data)} apps indexed.")
            return True
    except Exception as e:
        print(f"❌ Index corrupted: {e}")
        return False

def check_window_mgr():
    print_header("5. Checking Window Tracking")
    try:
        import win32gui
        hwnd = win32gui.GetForegroundWindow()
        title = win32gui.GetWindowText(hwnd)
        print(f"✅ Active window detection OK")
        print(f"   Foreground: '{title}'")
        return True
    except Exception as e:
        print(f"❌ Window detection failed: {e}")
        return False

def main():
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print_header("VARNA SYSTEM DIAGNOSTICS")
    print(f"Python: {sys.version.split(' ')[0]}")
    print(f"OS:     {sys.platform}")
    
    missing = check_dependencies()
    check_mic()
    check_speech_model()
    check_app_index()
    check_window_mgr()
    
    print_header("DIAGNOSTICS COMPLETE")
    if missing:
        print(f"Recommendation: pip install {' '.join(missing)}")
    else:
        print("Everything looks good! If issues persist, check logs/varna.log.")

if __name__ == "__main__":
    main()
