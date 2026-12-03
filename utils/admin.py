import ctypes
import subprocess
import sys
from pathlib import Path
from tkinter import messagebox
from app.constants import APP_TITLE

def ensure_admin():
    """Relaunch the app with a UAC elevation prompt when not already elevated."""
    if sys.platform != "win32":
        return True
    try:
        if ctypes.windll.shell32.IsUserAnAdmin():
            return True
        if getattr(sys, "frozen", False):
            executable = sys.executable
            parameters = subprocess.list2cmdline(sys.argv[1:])
        else:
            executable = sys.executable
            script = str(Path(__file__).resolve().parents[1] / "main.py")
            parameters = subprocess.list2cmdline([script, *sys.argv[1:]])
        result = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", executable, parameters or None,
            str(Path(sys.executable).resolve().parent), 1
        )
        # ShellExecute returns a value > 32 when the elevated process was started.
        if result > 32:
            return False
        if result == 5:
            messagebox.showerror(APP_TITLE, "Administrator permission was declined.")
        else:
            messagebox.showerror(APP_TITLE, f"Could not request Administrator privileges (code {result}).")
        return False
    except Exception as exc:
        try:
            messagebox.showerror(APP_TITLE, f"Could not request Administrator privileges:\n{exc}")
        except Exception:
            pass
        return False
