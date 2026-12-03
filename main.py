
import sys
import tkinter as tk
from pathlib import Path

APP_ROOT = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)

sys.pycache_prefix = str(APP_ROOT / "cache" / "pycache")

from gui.application import ControllerApp
from utils.admin import ensure_admin


def main():
    if not ensure_admin():
        return

    root = tk.Tk()
    ControllerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
