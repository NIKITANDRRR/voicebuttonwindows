# -*- coding: utf-8 -*-
"""Probe: does VoiceButton's keyboard-hook + Ctrl+V paste work WITHOUT admin rights?

Run as a standard user:  runas.exe /trustlevel:0x20000 "<pythonw> <this script> <out.json>"
Run elevated for a baseline:  "<python> <this script> <out.json>"

Writes a JSON protocol to argv[1] (default: %TEMP%\probe_no_admin.json).

Details of the two checks:
* F9 hook — `keyboard.hook()` counts F9 down/up. F9 is injected with raw
  Win32 `keybd_event(VK_F9)` because `keyboard.press_and_release()` sets an
  internal `is_replaying` flag that makes the library's own hook ignore the
  self-injected event (verified in keyboard/__init__.py send() ->
  direct_callback()). `keybd_event` is the exact primitive
  `keyboard.press_and_release()` calls internally (_winkeyboard.press() ->
  user32.keybd_event), minus that suppression flag — so the hook observes it.
* Ctrl+V paste — a unique "probe-<ms>" marker goes into the clipboard via
  pyperclip; synthetic Ctrl+V (keyboard.send) is injected ONLY while the
  probe's own tkinter window is confirmed foreground (GetForegroundWindow
  guard, so the marker is never pasted into another app). The Text widget is
  then read back. Clipboard is saved before and restored after.

Records NO real audio and does not touch the running tray app's files. The
injected F9 is a global key, so a running VoiceButton instance also observes
it (expected); it gates the ~50 ms empty recording through VAD (no output).
"""
import sys, os, time, json, platform, ctypes

def reconfigure_stdout():
    for s in (sys.stdout, sys.stderr):
        try:
            if s is not None and hasattr(s, "reconfigure"):
                s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

reconfigure_stdout()

OUT = sys.argv[1] if len(sys.argv) > 1 else r"C:\Users\user\AppData\Local\Temp\probe_no_admin.json"

result = {
    "admin": None,
    "platform": platform.platform(),
    "python": platform.python_version(),
    "hook_installed": False,
    "hook_saw_f9": False,
    "f9_down": 0,
    "f9_up": 0,
    "paste_delivered": False,
    "paste_marker": None,
    "text_content": "",
    "focus_ever_held": False,
    "fg_titles_seen": [],
    "clipboard_restored": False,
    "errors": [],
}

def note_error(tag, e):
    result["errors"].append(f"{tag}: {type(e).__name__}: {e}")

user32 = ctypes.windll.user32
user32.GetForegroundWindow.restype = ctypes.c_void_p
user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
user32.SetForegroundWindow.restype = ctypes.c_int
user32.BringWindowToTop.argtypes = [ctypes.c_void_p]
user32.keybd_event.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_ulong, ctypes.c_ulong]

def fg_hwnd():
    try:
        return int(user32.GetForegroundWindow())
    except Exception:
        return 0

def fg_title(hwnd):
    try:
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buf, 256)
        return buf.value
    except Exception:
        return "?"

def bring_foreground(hwnd):
    # ALT down/up grants foreground permission (bypasses the foreground lock),
    # then SetForegroundWindow.
    user32.keybd_event(0x12, 0, 0, 0)
    user32.keybd_event(0x12, 0, 0x2, 0)
    user32.SetForegroundWindow(hwnd)
    user32.BringWindowToTop(hwnd)

keyboard = None
state = {"down": 0, "up": 0}

# 1) admin check
try:
    result["admin"] = bool(ctypes.windll.shell32.IsUserAnAdmin())
except Exception as e:
    note_error("admin", e)

# 2) keyboard hook in the background listener thread
try:
    import keyboard
    def on_key(e):
        if getattr(e, "name", None) == "f9":
            if e.event_type == "down":
                state["down"] += 1
            elif e.event_type == "up":
                state["up"] += 1
    keyboard.hook(on_key)
    result["hook_installed"] = True
except Exception as e:
    note_error("keyboard.hook", e)

# 3) tkinter window with a Text widget, raised to front
import tkinter as tk
root = None
text = None
try:
    root = tk.Tk()
    root.title("probe-no-admin")
    root.geometry("520x260+120+120")
    text = tk.Text(root, height=12, width=64)
    text.pack(padx=8, pady=8)
    root.update()
    root.lift()
    root.attributes("-topmost", True)
    root.update()
    hwnd = root.winfo_id()
except Exception as e:
    note_error("tkinter", e)
    root = None
    text = None
    hwnd = 0

# 4) clipboard + synthetic Ctrl+V into the Text widget (guarded, retried)
if text is not None and keyboard is not None and hwnd:
    try:
        import pyperclip
        marker = f"probe-{int(time.time() * 1000)}"
        result["paste_marker"] = marker

        saved = None
        try:
            saved = pyperclip.paste()
        except Exception:
            saved = None

        for attempt in range(10):
            bring_foreground(hwnd)
            root.update()
            fg = fg_hwnd()
            t = fg_title(fg)
            if t and (t, fg) not in [(x[0], x[1]) for x in result["fg_titles_seen"]]:
                result["fg_titles_seen"].append([t, fg])
            if fg != hwnd:
                time.sleep(0.1)
                continue
            result["focus_ever_held"] = True
            text.focus_force()
            root.update()
            pyperclip.copy(marker)
            time.sleep(0.05)
            keyboard.send("ctrl+v")
            for _ in range(6):
                root.update()
                time.sleep(0.05)
            content = text.get("1.0", "end").strip()
            if marker in content:
                result["paste_delivered"] = True
                result["text_content"] = content[:300]
                break
            time.sleep(0.1)

        if not result["paste_delivered"] and result["text_content"] == "":
            try:
                result["text_content"] = text.get("1.0", "end").strip()[:300]
            except Exception:
                pass

        # restore the clipboard
        try:
            if saved is not None:
                pyperclip.copy(saved)
                result["clipboard_restored"] = True
        except Exception as e:
            note_error("clipboard_restore", e)
    except Exception as e:
        note_error("paste", e)

# 5) inject F9 at the Win32 level and let our own hook observe it
try:
    time.sleep(0.2)
    user32.keybd_event(0x78, 0, 0, 0)      # VK_F9 down
    time.sleep(0.05)
    user32.keybd_event(0x78, 0, 0x2, 0)    # VK_F9 up
    time.sleep(1.0)
    result["f9_down"] = state.get("down", 0)
    result["f9_up"] = state.get("up", 0)
    result["hook_saw_f9"] = state.get("down", 0) >= 1
except Exception as e:
    note_error("f9", e)

# 6) write the JSON protocol
try:
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
except Exception as e:
    note_error("write", e)

try:
    print(json.dumps(result, ensure_ascii=False, indent=2))
except Exception:
    pass

if root is not None:
    try:
        root.destroy()
    except Exception:
        pass

sys.exit(0)
