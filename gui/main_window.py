import math
import queue
import statistics
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
import hid
import vgamepad as vg
from interceptor_keyboard_mouse import Client

from app.constants import (APP_TITLE, CONFIG_PATH, VID, PID, RAW_ROWS_ON, RAW_ROWS_OFF,
    EMA_ALPHA, UPDATE_INTERVAL, BUTTON_THRESHOLD, INPUTS, KEY_CONFIG, OUTPUT_CHOICES,
    BUTTON_OUTPUTS, DEFAULT_CONFIG)
from config.config_manager import save_config, load_config
from core.analog import normalize_adc, apply_deadzone, apply_smooth_response, normalize_stick, build_outputs
from core.sensor import normalize_hardware_id, read_adc, read_matrix_report, sample_matrix, detect_changed_cell
from core.blocker import blocker_loop

class MainWindowMixin(object):
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("980x760")
        self.root.minsize(760, 560)

        self.config_data = load_config()
        self.selected_profile = tk.StringVar(
            value=self.config_data.get("active_profile", "Flight")
        )

        self.status_var = tk.StringVar(value="Stopped")
        self.sensor_var = tk.StringVar(value="Not connected")
        self.interceptor_var = tk.StringVar(value="Not initialized")
        self.blocked_var = tk.StringVar(value="None")
        enabled_groups = self.config_data.get("enabled_groups", {"wasd": True, "arrows": True})
        self.wasd_enabled_var = tk.BooleanVar(value=bool(enabled_groups.get("wasd", True)))
        self.arrows_enabled_var = tk.BooleanVar(value=bool(enabled_groups.get("arrows", True)))
        self.sensitivity_var = tk.IntVar(value=int(self.config_data.get("analog_sensitivity", 50)))
        # Shared live value: the worker reads this on every controller update.
        self.runtime_sensitivity = {"value": int(self.sensitivity_var.get())}
        self.scan_status_var = tk.StringVar(value="Not scanning")
        self.profile_label_var = tk.StringVar(value=self.selected_profile.get())

        self.live_vars = {
            key: tk.StringVar(value="0.0%") for key in INPUTS
        }
        self.axis_vars = {
            "LX": tk.StringVar(value="+0.00"),
            "LY": tk.StringVar(value="+0.00"),
            "RX": tk.StringVar(value="+0.00"),
            "RY": tk.StringVar(value="+0.00"),
            "LT": tk.StringVar(value="0.00"),
            "RT": tk.StringVar(value="0.00"),
        }

        self.mapping_vars = {}
        self.worker_thread = None
        self.stop_event = threading.Event()
        self.ui_queue = queue.Queue()
        self.runtime_errors = queue.Queue()
        self.running = False
        self.scan_thread = None
        self.scan_active = False
        self.scan_cancel = threading.Event()
        self.scan_inputs = list(INPUTS)

        self._build_style()
        self._build_ui()
        self._refresh_profile_list()
        self._load_mapping_editor()
        self.root.after(100, self._poll_queue)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)


    def _build_style(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure("Title.TLabel", font=("Segoe UI", 19, "bold"))
        style.configure("Subtitle.TLabel", font=("Segoe UI", 10))
        style.configure("Card.TLabelframe", padding=12)
        style.configure("Card.TLabelframe.Label", font=("Segoe UI", 10, "bold"))
        style.configure("Metric.TLabel", font=("Segoe UI", 16, "bold"))
        style.configure("Key.TLabel", font=("Segoe UI", 10, "bold"))
        style.configure("Primary.TButton", padding=(14, 8))
        style.configure("Treeview", rowheight=28)


    def _build_ui(self):
        outer = ttk.Frame(self.root, padding=18)
        outer.pack(fill="both", expand=True)

        header = ttk.Frame(outer)
        header.pack(fill="x", pady=(0, 14))

        title_box = ttk.Frame(header)
        title_box.pack(side="left", fill="x", expand=True)

        ttk.Label(title_box, text="AJAZZ Analog Controller", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            title_box,
            text="Dual-stick keyboard to virtual Xbox controller",
            style="Subtitle.TLabel"
        ).pack(anchor="w", pady=(3, 0))

        self.status_badge = ttk.Label(header, textvariable=self.status_var)
        self.status_badge.pack(side="right", padx=8)

        self.notebook = ttk.Notebook(outer)
        self.notebook.pack(fill="both", expand=True)

        self.dashboard_tab = ttk.Frame(self.notebook, padding=14)
        self.mapping_tab = ttk.Frame(self.notebook, padding=8)
        self.profiles_tab = ttk.Frame(self.notebook, padding=14)

        self.notebook.add(self.dashboard_tab, text="Dashboard")
        self.notebook.add(self.mapping_tab, text="Button Mapping")
        self.notebook.add(self.profiles_tab, text="Profiles")

        # Button Mapping contains more controls than can fit in the initial
        # window height. Put its contents in a scrollable canvas so controls
        # near the bottom (including Sensitivity) remain reachable.
        mapping_container = ttk.Frame(self.mapping_tab)
        mapping_container.pack(fill="both", expand=True)

        self.mapping_canvas = tk.Canvas(
            mapping_container,
            highlightthickness=0,
            borderwidth=0
        )
        mapping_scrollbar = ttk.Scrollbar(
            mapping_container,
            orient="vertical",
            command=self.mapping_canvas.yview
        )
        self.mapping_canvas.configure(yscrollcommand=mapping_scrollbar.set)

        mapping_scrollbar.pack(side="right", fill="y")
        self.mapping_canvas.pack(side="left", fill="both", expand=True)

        self.mapping_content = ttk.Frame(self.mapping_canvas)
        self.mapping_canvas_window = self.mapping_canvas.create_window(
            (0, 0),
            window=self.mapping_content,
            anchor="nw"
        )

        self.mapping_content.bind(
            "<Configure>",
            lambda event: self.mapping_canvas.configure(
                scrollregion=self.mapping_canvas.bbox("all")
            )
        )
        self.mapping_canvas.bind(
            "<Configure>",
            lambda event: self.mapping_canvas.itemconfigure(
                self.mapping_canvas_window,
                width=event.width
            )
        )

        # Windows mouse-wheel scrolling while the pointer is over this tab.
        self.mapping_canvas.bind("<Enter>", self._bind_mapping_mousewheel)
        self.mapping_canvas.bind("<Leave>", self._unbind_mapping_mousewheel)

        self._build_dashboard()
        self._build_mapping_tab()
        self._build_profiles_tab()

        footer = ttk.Frame(outer)
        footer.pack(fill="x", pady=(12, 0))
        ttk.Label(
            footer,
            text="Smooth response and device scan • Settings are saved to config.json",
            style="Subtitle.TLabel"
        ).pack(side="left")
        ttk.Button(footer, text="Open config folder", command=self._open_config_folder).pack(side="right")


    def _bind_mapping_mousewheel(self, event=None):
        self.root.bind_all("<MouseWheel>", self._on_mapping_mousewheel)


    def _unbind_mapping_mousewheel(self, event=None):
        self.root.unbind_all("<MouseWheel>")


    def _on_mapping_mousewheel(self, event):
        if self.notebook.select() == str(self.mapping_tab):
            self.mapping_canvas.yview_scroll(
                int(-event.delta / 120),
                "units"
            )


    def _poll_queue(self):
        try:
            while True:
                kind, payload = self.ui_queue.get_nowait()

                if kind == "status":
                    target, value = payload
                    if target == "sensor":
                        self.sensor_var.set(value)
                    elif target == "interceptor":
                        self.interceptor_var.set(value)
                    elif target == "main":
                        self.status_var.set(value)

                elif kind == "live":
                    values, outputs = payload
                    for key in INPUTS:
                        self.live_vars[key].set(f"{values[key] * 100:5.1f}%")
                        bar = getattr(self, f"bar_{key}", None)
                        if bar is not None and bar.winfo_exists():
                            bar["value"] = values[key] * 100

                    self.axis_vars["LX"].set(f"{outputs['LS'][0]:+.2f}")
                    self.axis_vars["LY"].set(f"{outputs['LS'][1]:+.2f}")
                    self.axis_vars["RX"].set(f"{outputs['RS'][0]:+.2f}")
                    self.axis_vars["RY"].set(f"{outputs['RS'][1]:+.2f}")
                    self.axis_vars["LT"].set(f"{outputs['LT']:.2f}")
                    self.axis_vars["RT"].set(f"{outputs['RT']:.2f}")

                elif kind == "blocked_live":
                    labels = {"UP": "↑", "DOWN": "↓", "LEFT": "←", "RIGHT": "→"}
                    names = [f"{labels.get(key, key)}: BLOCKED" for key in payload]
                    self.blocked_var.set("  |  ".join(names) if names else "None")

                elif kind == "scan_status":
                    self.scan_status_var.set(payload)

                elif kind == "scan_done":
                    self.scan_status_var.set(payload)
                    self._update_primary_action()
                    messagebox.showinfo("Scan complete", payload)

                elif kind == "scan_error":
                    self.scan_status_var.set("Scan failed")
                    self._update_primary_action()
                    messagebox.showerror("Scan failed", payload)

                elif kind == "scan_finished":
                    self.scan_active = False
                    self._hide_scan_progress()
                    self.scan_button.configure(state="normal")
                    self.scan_cancel_button.configure(state="disabled")
                    self._update_primary_action()

                elif kind == "error":
                    self.status_var.set("Error")
                    messagebox.showerror("Controller error", payload)

                elif kind == "stopped":
                    self.running = False
                    self.status_var.set("Stopped")
                    self.stop_button.configure(state="disabled")
                    self._update_primary_action()
                    self.wasd_check.configure(state="normal")
                    self.arrows_check.configure(state="normal")
                    self.sensor_var.set("Not connected")
                    self.interceptor_var.set("Not initialized")
                    self._clear_live_values()

        except queue.Empty:
            pass

        self.root.after(100, self._poll_queue)


    def _clear_live_values(self):
        for key in INPUTS:
            self.live_vars[key].set("0.0%")
            bar = getattr(self, f"bar_{key}", None)
            if bar:
                bar["value"] = 0
        for key in self.axis_vars:
            self.axis_vars[key].set("0.00" if key in ("LT", "RT") else "+0.00")


    def _open_config_folder(self):
        import os
        try:
            os.startfile(str(CONFIG_PATH.parent))
        except Exception as exc:
            messagebox.showerror("Open folder", str(exc))


    def _on_close(self):
        if self.running:
            if not messagebox.askyesno(
                "Exit",
                "Controller is running. Stop it and close the application?"
            ):
                return
            self.stop_event.set()
            self.root.after(150, self._wait_for_worker_close)
        else:
            self.root.destroy()


    def _wait_for_worker_close(self):
        if self.worker_thread and self.worker_thread.is_alive():
            self.root.after(100, self._wait_for_worker_close)
        else:
            self.root.destroy()
