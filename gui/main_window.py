import math
import queue
import statistics
import threading
import time
import tkinter as tk
from tkinter import ttk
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
        self.root.geometry("1180x820")
        self.root.minsize(860, 620)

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
        self.virtual_gamepad = None
        self.virtual_controller_ready = False
        self.virtual_controller_error = None
        self.virtual_controller_shutdown = threading.Event()
        self.virtual_controller_thread = None
        self.virtual_controller_status_var = tk.StringVar(value="Connecting to ViGEmBus...")
        self._closing = False

        self._build_style()
        self._build_ui()
        self._refresh_profile_list()
        self._load_mapping_editor()
        self.root.after(100, self._poll_queue)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._initialize_virtual_controller_async()


    def _build_style(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        self.colors = {
            "background": "#0B0F14", "surface": "#111820", "raised": "#17212B",
            "border": "#263544", "text": "#E7F0F7", "muted": "#8EA2B3",
            "cyan": "#31D7F5", "cyan_dark": "#123C49", "success": "#48D6B0",
            "danger": "#F47787", "track": "#202E3A",
        }
        c = self.colors
        self.root.configure(bg=c["background"])
        style.configure(".", background=c["background"], foreground=c["text"],
                        font=("Segoe UI", 10))
        style.configure("TFrame", background=c["background"])
        style.configure("Card.TFrame", background=c["surface"])
        style.configure("TLabel", background=c["background"], foreground=c["text"])
        style.configure("Card.TLabel", background=c["surface"], foreground=c["text"])
        style.configure("CardMuted.TLabel", background=c["surface"], foreground=c["muted"])
        style.configure("CardSection.TLabel", background=c["surface"], foreground=c["text"],
                        font=("Segoe UI", 10, "bold"))
        style.configure("Subtitle.TLabel", foreground=c["muted"], font=("Segoe UI", 9))
        style.configure("Title.TLabel", foreground=c["text"], font=("Segoe UI", 20, "bold"))
        style.configure("Section.TLabel", foreground=c["text"], font=("Segoe UI", 12, "bold"))
        style.configure("Card.TLabelframe", background=c["surface"], bordercolor=c["border"],
                        relief="solid", padding=14)
        style.configure("Card.TLabelframe.Label", background=c["surface"],
                        foreground=c["cyan"], font=("Segoe UI", 9, "bold"))
        style.configure("Metric.TLabel", background=c["surface"], foreground=c["cyan"],
                        font=("Segoe UI", 17, "bold"))
        style.configure("Key.TLabel", foreground=c["text"], font=("Segoe UI", 10, "bold"))
        style.configure("Primary.TButton", background=c["cyan_dark"], foreground=c["cyan"],
                        bordercolor=c["cyan"], padding=(14, 9), font=("Segoe UI", 9, "bold"))
        style.map("Primary.TButton", background=[("active", "#1B5261"), ("disabled", c["raised"])],
                  foreground=[("disabled", c["muted"])])
        style.configure("TButton", background=c["raised"], foreground=c["text"],
                        bordercolor=c["border"], padding=(10, 7))
        style.map("TButton", background=[("active", "#233543"), ("disabled", c["surface"])],
                  foreground=[("disabled", c["muted"])])
        style.configure("TCheckbutton", background=c["surface"], foreground=c["text"])
        style.configure("Card.TCheckbutton", background=c["surface"], foreground=c["text"])
        style.map("Card.TCheckbutton", background=[("active", c["surface"])],
                  foreground=[("disabled", c["muted"])])
        style.map("TCheckbutton", background=[("active", c["surface"])],
                  foreground=[("disabled", c["muted"])])
        style.configure("TCombobox", fieldbackground=c["raised"], background=c["raised"],
                        foreground=c["text"], arrowcolor=c["cyan"], bordercolor=c["border"])
        style.map("TCombobox", fieldbackground=[("readonly", c["raised"])],
                  foreground=[("readonly", c["text"])])
        style.configure("TScrollbar", background=c["surface"], troughcolor=c["background"],
                        bordercolor=c["background"], arrowcolor=c["muted"])
        style.configure("Horizontal.TProgressbar", background=c["cyan"],
                        troughcolor=c["track"], bordercolor=c["track"])
        style.configure("Treeview", rowheight=30, background=c["surface"],
                        fieldbackground=c["surface"], foreground=c["text"])


    def _build_ui(self):
        outer = ttk.Frame(self.root, padding=(22, 18, 22, 14))
        outer.pack(fill="both", expand=True)
        outer.grid_rowconfigure(1, weight=1)
        outer.grid_columnconfigure(0, weight=1)

        header = ttk.Frame(outer)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 16))
        brand = ttk.Frame(header)
        brand.pack(side="left", fill="x", expand=True)
        ttk.Label(brand, text="AJAZZ", foreground=self.colors["cyan"],
                  font=("Segoe UI", 10, "bold")).pack(anchor="w")
        ttk.Label(brand, text="Analog Controller", style="Title.TLabel").pack(anchor="w")
        ttk.Label(brand, text="HALL EFFECT INPUT SYSTEM", style="Subtitle.TLabel").pack(anchor="w", pady=(2, 0))
        self.status_badge = tk.Label(header, textvariable=self.status_var,
                                     bg=self.colors["raised"], fg=self.colors["cyan"],
                                     padx=12, pady=7, font=("Segoe UI", 9, "bold"))
        self.status_badge.pack(side="right", anchor="center")

        shell = ttk.Frame(outer)
        shell.grid(row=1, column=0, sticky="nsew")
        shell.grid_rowconfigure(0, weight=1)
        shell.grid_columnconfigure(1, weight=1)
        self.sidebar = tk.Frame(shell, bg=self.colors["surface"], width=204,
                                highlightthickness=1, highlightbackground=self.colors["border"])
        self.sidebar.grid(row=0, column=0, sticky="nsw", padx=(0, 16))
        self.sidebar.grid_propagate(False)
        tk.Label(self.sidebar, text="WORKSPACE", bg=self.colors["surface"],
                 fg=self.colors["muted"], font=("Segoe UI", 8, "bold"),
                 anchor="w").pack(fill="x", padx=15, pady=(18, 10))
        self.page_buttons = {}
        pages = (("Dashboard", "⌂"), ("Button Mapping", "⌘"), ("Sensitivity", "◉"),
                 ("Profiles", "▤"), ("Settings", "⚙"), ("About", "i"))
        for page_name, icon in pages:
            button = tk.Button(self.sidebar, text=f"{icon}   {page_name}", anchor="w",
                               relief="flat", bd=0, cursor="hand2", padx=14, pady=11,
                               font=("Segoe UI", 9, "bold"),
                               command=lambda name=page_name: self._show_page(name))
            button.pack(fill="x", padx=8, pady=2)
            self.page_buttons[page_name] = button

        content = ttk.Frame(shell)
        content.grid(row=0, column=1, sticky="nsew")
        content.grid_rowconfigure(0, weight=1)
        content.grid_columnconfigure(0, weight=1)
        self.page_frames = {
            "Dashboard": ttk.Frame(content, padding=(4, 2, 6, 6)),
            "Button Mapping": ttk.Frame(content, padding=(4, 2, 6, 6)),
            "Sensitivity": ttk.Frame(content, padding=(4, 2, 6, 6)),
            "Profiles": ttk.Frame(content, padding=(4, 2, 6, 6)),
            "Settings": ttk.Frame(content, padding=(4, 2, 6, 6)),
            "About": ttk.Frame(content, padding=(4, 2, 6, 6)),
        }
        self.dashboard_tab = self.page_frames["Dashboard"]
        self.mapping_tab = self.page_frames["Button Mapping"]
        self.sensitivity_tab = self.page_frames["Sensitivity"]
        self.profiles_tab = self.page_frames["Profiles"]
        self.settings_tab = self.page_frames["Settings"]
        self.about_tab = self.page_frames["About"]
        self.active_page = "Dashboard"

        # Keep the detailed mapping controls reachable at compact window sizes.
        mapping_container = ttk.Frame(self.mapping_tab)
        mapping_container.pack(fill="both", expand=True)

        self.mapping_canvas = tk.Canvas(
            mapping_container,
            highlightthickness=0,
            borderwidth=0,
            background=self.colors["background"],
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
        self._build_sensitivity_page()
        self._build_settings_page()
        self._build_about_page()
        self.status_var.trace_add("write", self._refresh_status_badge)
        self._show_page("Dashboard")

    def _page_heading(self, parent, title, subtitle):
        ttk.Label(parent, text=title, style="Title.TLabel").pack(anchor="w")
        ttk.Label(parent, text=subtitle, style="Subtitle.TLabel").pack(anchor="w", pady=(3, 16))

    def _build_sensitivity_page(self):
        page = self.sensitivity_tab
        self._page_heading(page, "Sensitivity", "Tune how analog travel becomes virtual stick movement.")
        card = ttk.LabelFrame(page, text="RESPONSE SPEED", style="Card.TLabelframe")
        card.pack(fill="x", pady=(2, 12))
        ttk.Label(card, text="Live adjustment · changes apply to the running response immediately",
                  style="CardMuted.TLabel").pack(anchor="w", pady=(1, 16))
        value_row = ttk.Frame(card, style="Card.TFrame")
        value_row.pack(fill="x", pady=(0, 8))
        ttk.Label(value_row, text="Analog sensitivity", style="CardSection.TLabel").pack(side="left")
        self.sensitivity_value_badge = tk.Label(value_row, text=str(self.sensitivity_var.get()),
            bg=self.colors["cyan_dark"], fg=self.colors["cyan"], padx=12, pady=6,
            font=("Segoe UI", 15, "bold"))
        self.sensitivity_value_badge.pack(side="right")
        self.sensitivity_value_label = self.sensitivity_value_badge
        self.sensitivity_scale = tk.Scale(card, from_=1, to=100, orient="horizontal",
            resolution=1, showvalue=False, highlightthickness=0, bd=0, relief="flat",
            troughcolor=self.colors["track"], activebackground=self.colors["cyan"],
            bg=self.colors["surface"], fg=self.colors["text"],
            sliderrelief="flat", sliderlength=20, command=self._on_sensitivity_changed)
        self.sensitivity_scale.pack(fill="x", pady=(2, 0))
        self.sensitivity_scale.set(self.sensitivity_var.get())
        bounds = ttk.Frame(card, style="Card.TFrame")
        bounds.pack(fill="x", pady=(4, 12))
        ttk.Label(bounds, text="LOW · deeper press", style="CardMuted.TLabel").pack(side="left")
        ttk.Label(bounds, text="FAST · shorter press", style="CardMuted.TLabel").pack(side="right")
        ttk.Button(card, text="Save Sensitivity", style="Primary.TButton",
                   command=self._save_sensitivity).pack(anchor="e")
        detail = ttk.LabelFrame(page, text="HOW IT FEELS", style="Card.TLabelframe")
        detail.pack(fill="x")
        ttk.Label(detail, text="A lower value reaches full stick movement with a deeper key press. "
                  "A higher value reaches full movement with a shorter press.",
                  style="Card.TLabel", wraplength=720, justify="left").pack(anchor="w")

    def _build_settings_page(self):
        page = self.settings_tab
        self._page_heading(page, "Settings", "Choose which keyboard groups control each virtual stick.")
        groups = ttk.LabelFrame(page, text="INPUT GROUPS", style="Card.TLabelframe")
        groups.pack(fill="x", pady=(2, 12))
        self.wasd_check = ttk.Checkbutton(groups, text="WASD  ·  Left Stick",
            variable=self.wasd_enabled_var, command=self._save_input_groups)
        self.wasd_check.pack(fill="x", anchor="w", pady=(2, 9))
        self.arrows_check = ttk.Checkbutton(groups, text="Arrow Keys  ·  Right Stick",
            variable=self.arrows_enabled_var, command=self._save_input_groups)
        self.arrows_check.pack(fill="x", anchor="w", pady=(0, 8))
        ttk.Label(groups, text="Disabled groups pass through as normal keyboard input.",
                  style="CardMuted.TLabel").pack(anchor="w")
        storage = ttk.LabelFrame(page, text="CONFIGURATION", style="Card.TLabelframe")
        storage.pack(fill="x")
        ttk.Label(storage, text="Profiles, mappings, scan results and sensitivity are saved in config.json.",
                  style="CardMuted.TLabel", wraplength=700).pack(anchor="w", pady=(0, 10))
        ttk.Button(storage, text="Open config folder", command=self._open_config_folder).pack(anchor="w")

    def _build_about_page(self):
        page = self.about_tab
        self._page_heading(page, "About", "AJAZZ Analog Controller")
        card = ttk.LabelFrame(page, text="APPLICATION", style="Card.TLabelframe")
        card.pack(fill="x", pady=(2, 12))
        ttk.Label(card, text="Keyboard to virtual Xbox controller", style="CardSection.TLabel").pack(anchor="w")
        ttk.Label(card, text="A Tkinter desktop utility for AJAZZ Hall Effect input devices.",
                  style="CardMuted.TLabel").pack(anchor="w", pady=(5, 0))
        ttk.Label(card, text="Version · Development build", style="CardMuted.TLabel").pack(anchor="w", pady=(10, 0))
        device = ttk.LabelFrame(page, text="SUPPORTED INPUT", style="Card.TLabelframe")
        device.pack(fill="x")
        ttk.Label(device, text="AJAZZ HID · VID 0416 / PID 7372 · Raw-row sensor protocol · Interceptor keyboard capture · Virtual Xbox controller",
                  style="Card.TLabel", wraplength=740, justify="left").pack(anchor="w")

    def _refresh_status_badge(self, *_):
        value = self.status_var.get().lower()
        color = self.colors["success"] if value in ("running", "ready") else self.colors["danger"] if "error" in value else self.colors["cyan"]
        self.status_badge.configure(fg=color)

    def _show_page(self, name):
        if name not in self.page_frames:
            return
        for frame in self.page_frames.values():
            frame.grid_forget()
        self.page_frames[name].grid(row=0, column=0, sticky="nsew")
        self.active_page = name
        for page_name, button in self.page_buttons.items():
            active = page_name == name
            button.configure(bg=self.colors["cyan_dark"] if active else self.colors["surface"],
                             fg=self.colors["cyan"] if active else self.colors["muted"],
                             activebackground=self.colors["raised"],
                             activeforeground=self.colors["text"])


    def _bind_mapping_mousewheel(self, event=None):
        self.root.bind_all("<MouseWheel>", self._on_mapping_mousewheel)


    def _unbind_mapping_mousewheel(self, event=None):
        self.root.unbind_all("<MouseWheel>")


    def _on_mapping_mousewheel(self, event):
        if self.active_page == "Button Mapping":
            self.mapping_canvas.yview_scroll(
                int(-event.delta / 120),
                "units"
            )

    def _show_dialog(self, title, message, kind="info"):
        colors = self.colors
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.configure(bg=colors["surface"])
        dialog.transient(self.root)
        dialog.resizable(False, False)
        dialog.grab_set()
        body = tk.Frame(dialog, bg=colors["surface"], padx=22, pady=20)
        body.pack(fill="both", expand=True)
        accent = colors["danger"] if kind == "error" else "#F8D775" if kind == "warning" else colors["cyan"]
        tk.Label(body, text=title, bg=colors["surface"], fg=accent,
                 font=("Segoe UI", 12, "bold"), anchor="w").pack(fill="x")
        tk.Label(body, text=message, bg=colors["surface"], fg=colors["text"],
                 font=("Segoe UI", 9), justify="left", wraplength=420,
                 anchor="w").pack(fill="x", pady=(10, 18))
        tk.Button(body, text="OK", command=dialog.destroy, bg=colors["cyan_dark"],
                  fg=colors["cyan"], activebackground=colors["raised"],
                  activeforeground=colors["text"], relief="flat", padx=18,
                  pady=7, cursor="hand2").pack(anchor="e")
        dialog.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - dialog.winfo_width()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - dialog.winfo_height()) // 2
        dialog.geometry(f"+{max(0, x)}+{max(0, y)}")
        dialog.wait_window()

    def _confirm_dialog(self, title, message):
        colors = self.colors
        result = {"value": False}
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.configure(bg=colors["surface"])
        dialog.transient(self.root)
        dialog.resizable(False, False)
        dialog.grab_set()
        body = tk.Frame(dialog, bg=colors["surface"], padx=22, pady=20)
        body.pack(fill="both", expand=True)
        tk.Label(body, text=title, bg=colors["surface"], fg=colors["cyan"],
                 font=("Segoe UI", 12, "bold"), anchor="w").pack(fill="x")
        tk.Label(body, text=message, bg=colors["surface"], fg=colors["text"],
                 justify="left", wraplength=420, anchor="w").pack(fill="x", pady=(10, 18))
        actions = tk.Frame(body, bg=colors["surface"])
        actions.pack(anchor="e")
        tk.Button(actions, text="Cancel", command=dialog.destroy, bg=colors["raised"],
                  fg=colors["muted"], relief="flat", padx=14, pady=7).pack(side="left", padx=(0, 8))
        def accept():
            result["value"] = True
            dialog.destroy()
        tk.Button(actions, text="Continue", command=accept, bg=colors["cyan_dark"],
                  fg=colors["cyan"], relief="flat", padx=14, pady=7).pack(side="left")
        dialog.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - dialog.winfo_width()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - dialog.winfo_height()) // 2
        dialog.geometry(f"+{max(0, x)}+{max(0, y)}")
        dialog.wait_window()
        return result["value"]

    def _prompt_dialog(self, title, prompt):
        colors = self.colors
        result = {"value": None}
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.configure(bg=colors["surface"])
        dialog.transient(self.root)
        dialog.resizable(False, False)
        dialog.grab_set()
        body = tk.Frame(dialog, bg=colors["surface"], padx=22, pady=20)
        body.pack(fill="both", expand=True)
        tk.Label(body, text=title, bg=colors["surface"], fg=colors["cyan"],
                 font=("Segoe UI", 12, "bold"), anchor="w").pack(fill="x")
        tk.Label(body, text=prompt, bg=colors["surface"], fg=colors["text"],
                 anchor="w").pack(fill="x", pady=(10, 7))
        entry = tk.Entry(body, bg=colors["raised"], fg=colors["text"],
                         insertbackground=colors["cyan"], relief="flat")
        entry.pack(fill="x", ipady=7)
        actions = tk.Frame(body, bg=colors["surface"])
        actions.pack(anchor="e", pady=(16, 0))
        tk.Button(actions, text="Cancel", command=dialog.destroy, bg=colors["raised"],
                  fg=colors["muted"], relief="flat", padx=14, pady=7).pack(side="left", padx=(0, 8))
        def accept():
            result["value"] = entry.get()
            dialog.destroy()
        tk.Button(actions, text="Create", command=accept, bg=colors["cyan_dark"],
                  fg=colors["cyan"], relief="flat", padx=14, pady=7).pack(side="left")
        entry.bind("<Return>", lambda _event: accept())
        dialog.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - dialog.winfo_width()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - dialog.winfo_height()) // 2
        dialog.geometry(f"+{max(0, x)}+{max(0, y)}")
        entry.focus_set()
        dialog.wait_window()
        return result["value"]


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

                elif kind == "virtual_status":
                    self.virtual_controller_status_var.set(payload)
                    if payload == "Connected":
                        self.virtual_controller_ready = True
                    self._update_primary_action()

                elif kind == "scan_status":
                    self.scan_status_var.set(payload)

                elif kind == "scan_done":
                    self.scan_status_var.set(payload)
                    self._update_primary_action()
                    self._show_dialog("Scan complete", payload)

                elif kind == "scan_error":
                    self.scan_status_var.set("Scan failed")
                    self._update_primary_action()
                    self._show_dialog("Scan failed", payload, "error")

                elif kind == "scan_finished":
                    self.scan_active = False
                    self._hide_scan_progress()
                    self.scan_button.configure(state="normal")
                    self.scan_cancel_button.configure(state="disabled")
                    self._update_primary_action()

                elif kind == "error":
                    self.status_var.set("Error")
                    self._show_dialog("Controller error", payload, "error")

                elif kind == "stopped":
                    self.running = False
                    self.status_var.set("Stopped")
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
            self._show_dialog("Open folder", str(exc), "error")


    def _on_close(self):
        if self._closing:
            return

        operations_active = self.running or self.scan_active
        if operations_active:
            if not self._confirm_dialog(
                "Exit",
                "An operation is active. Stop it, release the virtual controller, and close the application?"
            ):
                return

        self._closing = True
        self.stop_event.set()
        self.scan_cancel.set()
        self.virtual_controller_shutdown.set()
        self.root.after(100, self._wait_for_operations_close)

    def _wait_for_operations_close(self):
        threads = (
            self.worker_thread,
            self.scan_thread,
            self.virtual_controller_thread,
        )
        if any(thread and thread.is_alive() for thread in threads):
            self.root.after(100, self._wait_for_operations_close)
            return

        self._unplug_virtual_controller()
        self.root.destroy()

