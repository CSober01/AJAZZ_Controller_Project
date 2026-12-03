import json
import math
import ctypes
import subprocess
import queue
import statistics
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox, simpledialog

import hid
import vgamepad as vg
from interceptor_keyboard_mouse import Client


# =========================================================
# APP / HARDWARE CONFIGURATION
# =========================================================

APP_TITLE = "AJAZZ Analog Controller"
CONFIG_PATH = (Path(sys.executable).resolve().parent / "config.json"
               if getattr(sys, "frozen", False)
               else Path(__file__).resolve().parent / "config.json")

VID = 0x0416
PID = 0x7372


RAW_ROWS_ON = bytes([0x01, 0x23, 0, 0, 0, 0, 0x01])
RAW_ROWS_OFF = bytes([0x01, 0x23])

EMA_ALPHA = 0.40
UPDATE_INTERVAL = 0.01
BUTTON_THRESHOLD = 0.50

INPUTS = ("W", "S", "A", "D", "UP", "DOWN", "LEFT", "RIGHT")

KEY_CONFIG = {
    "W": {"row": 3, "col": 2, "released": 2327, "pressed": 1398, "deadzone": 0.04},
    "A": {"row": 4, "col": 2, "released": 2232, "pressed": 1292, "deadzone": 0.04},
    "S": {"row": 4, "col": 3, "released": 2320, "pressed": 1313, "deadzone": 0.04},
    "D": {"row": 4, "col": 4, "released": 2246, "pressed": 1293, "deadzone": 0.04},
    "UP": {"row": 5, "col": 14, "released": 2296, "pressed": 1314, "deadzone": 0.04},
    "DOWN": {"row": 6, "col": 14, "released": 2282, "pressed": 1279, "deadzone": 0.04},
    "LEFT": {"row": 6, "col": 13, "released": 2182, "pressed": 1263, "deadzone": 0.04},
    "RIGHT": {"row": 6, "col": 15, "released": 2205, "pressed": 1263, "deadzone": 0.04},
}

OUTPUT_CHOICES = [
    "NONE", "RT", "LT", "LB", "RB", "A", "B", "X", "Y",
    "LS_X+", "LS_X-", "LS_Y+", "LS_Y-",
    "RS_X+", "RS_X-", "RS_Y+", "RS_Y-",
]

BUTTON_OUTPUTS = {
    "LB": vg.XUSB_BUTTON.XUSB_GAMEPAD_LEFT_SHOULDER,
    "RB": vg.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_SHOULDER,
    "A": vg.XUSB_BUTTON.XUSB_GAMEPAD_A,
    "B": vg.XUSB_BUTTON.XUSB_GAMEPAD_B,
    "X": vg.XUSB_BUTTON.XUSB_GAMEPAD_X,
    "Y": vg.XUSB_BUTTON.XUSB_GAMEPAD_Y,
}

DEFAULT_CONFIG = {
    "active_profile": "Flight",
    "profiles": {
        "Flight": {
            "W": "RT", "S": "LT", "A": "LB", "D": "RB",
            "UP": "LS_Y+", "DOWN": "LS_Y-",
            "LEFT": "LS_X-", "RIGHT": "LS_X+",
        },
        "Driving": {
            "W": "RT", "S": "LT",
            "A": "LS_X-", "D": "LS_X+",
            "UP": "RS_Y+", "DOWN": "RS_Y-",
            "LEFT": "RS_X-", "RIGHT": "RS_X+",
        },
        "Dual Stick": {
            "W": "LS_Y+", "S": "LS_Y-", "A": "LS_X-", "D": "LS_X+",
            "UP": "RS_Y+", "DOWN": "RS_Y-", "LEFT": "RS_X-", "RIGHT": "RS_X+",
        },
    },
    "enabled_groups": {"wasd": True, "arrows": True},
    "analog_sensitivity": 50,
    "key_sensors": {},
    "blocked_scan_codes": {"W": 17, "S": 31, "A": 30, "D": 32,
                            "UP": 72, "DOWN": 80, "LEFT": 75, "RIGHT": 77},
    "sensor_device": {"vid": 0x0416, "pid": 0x7372,
                      "usage_page": 0xFF1B, "usage": 0x0091},
}


# =========================================================
# CONFIG FILE
# =========================================================

def save_config(data):
    temp_path = CONFIG_PATH.with_suffix(".tmp")
    with temp_path.open("w", encoding="utf-8") as file:
        json.dump(data, file, indent=4, ensure_ascii=False)
    temp_path.replace(CONFIG_PATH)


def load_config():
    if not CONFIG_PATH.exists():
        save_config(DEFAULT_CONFIG)
        return json.loads(json.dumps(DEFAULT_CONFIG))

    try:
        with CONFIG_PATH.open("r", encoding="utf-8") as file:
            data = json.load(file)

        if not isinstance(data.get("profiles"), dict) or not data["profiles"]:
            raise ValueError("Missing profiles")

        for name, mapping in data["profiles"].items():
            if not isinstance(mapping, dict):
                raise ValueError(f"Invalid profile: {name}")
            for key in INPUTS:
                value = mapping.get(key, "NONE")
                if value not in OUTPUT_CHOICES:
                    raise ValueError(f"Invalid output: {name}.{key}")
                mapping[key] = value

        if data.get("active_profile") not in data["profiles"]:
            data["active_profile"] = next(iter(data["profiles"]))
        data.setdefault("analog_sensitivity", 50)
        data.setdefault("enabled_groups", {"wasd": True, "arrows": True})
        data["enabled_groups"].setdefault("wasd", True)
        data["enabled_groups"].setdefault("arrows", True)
        # Keep the new ready-to-use dual-stick profile available in older configs.
        data.setdefault("profiles", {}).setdefault(
            "Dual Stick", dict(DEFAULT_CONFIG["profiles"]["Dual Stick"])
        )
        data.setdefault("key_sensors", {})
        data.setdefault("blocked_scan_codes", dict(DEFAULT_CONFIG["blocked_scan_codes"]))
        data.setdefault("sensor_device", dict(DEFAULT_CONFIG["sensor_device"]))
        data["analog_sensitivity"] = max(1, min(100, int(data["analog_sensitivity"])))

        return data

    except Exception as exc:
        messagebox.showwarning(
            "Config file",
            f"Could not read config.json:\n{exc}\n\nBuilt-in defaults will be used."
        )
        return json.loads(json.dumps(DEFAULT_CONFIG))


# =========================================================
# SENSOR / CONTROLLER HELPERS
# =========================================================

def normalize_hardware_id(value):
    return str(value).strip().upper()


def read_adc(report, config):
    if report[0] != 0x01 or report[4] != config["row"] or report[5] != 44:
        return None
    offset = 6 + config["col"] * 2
    return (report[offset] << 8) | report[offset + 1]


def normalize_adc(adc, config):
    span = config["released"] - config["pressed"]
    if span == 0:
        return 0.0
    value = (config["released"] - adc) / span
    return max(0.0, min(1.0, value))


def apply_deadzone(value, deadzone):
    if value <= deadzone:
        return 0.0
    return (value - deadzone) / (1.0 - deadzone)


def apply_smooth_response(position, sensitivity):
    """1 is slowest (needs deep travel); 100 is fastest (short travel)."""
    sensitivity = max(1, min(100, int(sensitivity)))
    actuation = 0.50 - ((sensitivity - 1) / 99.0) * 0.45
    actuation = max(0.05, min(0.50, actuation))
    if position <= actuation:
        return 0.0
    x = (position - actuation) / (1.0 - actuation)
    x = max(0.0, min(1.0, x))
    return x * x * (3.0 - 2.0 * x)


def read_matrix_report(report):
    """Decode the AJAZZ raw-row report layout; unknown HID protocols need an adapter."""
    if len(report) < 64 or report[0] != 0x01 or report[5] != 44:
        return {}
    row = report[4]
    values = {}
    for col in range(29):
        offset = 6 + col * 2
        if offset + 1 >= len(report):
            break
        value = (report[offset] << 8) | report[offset + 1]
        if value:
            values[(row, col)] = value
    return values


def sample_matrix(hid_device, duration=0.25):
    samples = {}
    deadline = time.monotonic() + duration
    while time.monotonic() < deadline:
        reports = hid_device.read(64)
        if reports:
            for cell, value in read_matrix_report(bytes(reports)).items():
                samples.setdefault(cell, []).append(value)
        else:
            time.sleep(0.002)
    return {cell: int(statistics.median(values)) for cell, values in samples.items() if values}


def detect_changed_cell(released, pressed):
    candidates = []
    for cell, base in released.items():
        if cell not in pressed:
            continue
        delta = base - pressed[cell]  # AJAZZ ADC decreases when pressed
        if delta > 0:
            candidates.append((delta, cell, base, pressed[cell]))
    if not candidates:
        return None
    delta, cell, base, down = max(candidates)
    if delta < 80:
        return None
    return {"row": cell[0], "col": cell[1],
            "released": base, "pressed": down, "deadzone": 0.04}


def normalize_stick(x, y):
    magnitude = math.hypot(x, y)
    if magnitude > 1.0:
        x /= magnitude
        y /= magnitude
    return x, y


def build_outputs(values, mapping):
    result = {
        "RT": 0.0, "LT": 0.0,
        "LS_X+": 0.0, "LS_X-": 0.0,
        "LS_Y+": 0.0, "LS_Y-": 0.0,
        "RS_X+": 0.0, "RS_X-": 0.0,
        "RS_Y+": 0.0, "RS_Y-": 0.0,
        "LB": False, "RB": False,
        "A": False, "B": False, "X": False, "Y": False,
    }

    for input_key, output_key in mapping.items():
        value = values.get(input_key, 0.0)

        if output_key == "NONE":
            continue
        if output_key in ("RT", "LT"):
            result[output_key] = max(result[output_key], value)
        elif output_key in BUTTON_OUTPUTS:
            result[output_key] = result[output_key] or value >= BUTTON_THRESHOLD
        elif output_key in result:
            result[output_key] = max(result[output_key], value)

    left_stick = normalize_stick(
        result["LS_X+"] - result["LS_X-"],
        result["LS_Y+"] - result["LS_Y-"],
    )
    right_stick = normalize_stick(
        result["RS_X+"] - result["RS_X-"],
        result["RS_Y+"] - result["RS_Y-"],
    )

    return {
        "LT": result["LT"],
        "RT": result["RT"],
        "LS": left_stick,
        "RS": right_stick,
        "BUTTONS": {key: result[key] for key in BUTTON_OUTPUTS},
    }


def blocker_loop(client, target_tokens, stop_event, scan_codes_by_key, enabled_keys, errors, ui_queue):
    """Block only enabled mapped keys and publish the keys currently held."""
    held_blocked = set()
    try:
        while not stop_event.is_set():
            batch = client.receive(timeout=100)
            for event in batch:
                if event.kind != "keyboard" or event.token not in target_tokens:
                    continue
                state = event.state
                code = state.get("scan_code")
                flags = int(state.get("flags", 0))
                is_release = bool(flags & 0x01)
                matched = next((key for key in enabled_keys
                                if scan_codes_by_key.get(key) is not None
                                and int(scan_codes_by_key[key]) == int(code or -1)), None)
                if matched:
                    event.blocked = True
                    if is_release:
                        held_blocked.discard(matched)
                    else:
                        held_blocked.add(matched)
            ui_queue.put(("blocked_live", sorted(held_blocked, key=lambda k: INPUTS.index(k))))
            if batch:
                client.send(batch)
    except Exception as exc:
        if not stop_event.is_set():
            errors.put(f"Interceptor error: {exc}")
            stop_event.set()


# =========================================================
# TKINTER GUI
# =========================================================

class ControllerApp:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("980x760")
        self.root.minsize(820, 620)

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
        self.mapping_tab = ttk.Frame(self.notebook, padding=14)
        self.profiles_tab = ttk.Frame(self.notebook, padding=14)

        self.notebook.add(self.dashboard_tab, text="Dashboard")
        self.notebook.add(self.mapping_tab, text="Button Mapping")
        self.notebook.add(self.profiles_tab, text="Profiles")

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

    def _build_dashboard(self):
        tab = self.dashboard_tab

        top = ttk.Frame(tab)
        top.pack(fill="x")

        profile_card = ttk.LabelFrame(top, text="Active Profile", style="Card.TLabelframe")
        profile_card.pack(side="left", fill="both", expand=True, padx=(0, 8))

        self.dashboard_profile = ttk.Combobox(
            profile_card, textvariable=self.selected_profile,
            state="readonly", width=22
        )
        self.dashboard_profile.pack(anchor="w", pady=(4, 8))
        self.dashboard_profile.bind("<<ComboboxSelected>>", self._on_profile_selected)

        self.profile_label = ttk.Label(profile_card, textvariable=self.profile_label_var)
        self.profile_label.pack(anchor="w")

        action_card = ttk.LabelFrame(top, text="Controller", style="Card.TLabelframe")
        action_card.pack(side="left", fill="both", expand=True, padx=(8, 0))

        self.start_button = ttk.Button(
            action_card, text="Start Controller",
            style="Primary.TButton", command=self.start_controller
        )
        self.start_button.pack(fill="x", pady=(3, 6))

        self.stop_button = ttk.Button(
            action_card, text="Stop Controller",
            command=self.stop_controller, state="disabled"
        )
        self.stop_button.pack(fill="x")

        status_card = ttk.LabelFrame(tab, text="Device Status", style="Card.TLabelframe")
        status_card.pack(fill="x", pady=12)

        status_grid = ttk.Frame(status_card)
        status_grid.pack(fill="x")
        self._status_row(status_grid, 0, "Sensor HID (MI_02)", self.sensor_var)
        self._status_row(status_grid, 1, "Keyboard Interceptor (MI_01)", self.interceptor_var)
        self._status_row(status_grid, 2, "Currently blocked", self.blocked_var)
        status_grid.grid_columnconfigure(1, minsize=330, weight=1)
        self.blocked_status_label = status_grid.grid_slaves(row=2, column=1)[0]
        self.blocked_status_label.configure(width=42, anchor="w")

        live_card = ttk.LabelFrame(tab, text="Live Sensor Monitor", style="Card.TLabelframe")
        live_card.pack(fill="both", expand=True)

        sensor_frame = ttk.Frame(live_card)
        sensor_frame.pack(fill="x", pady=(2, 10))

        left = ttk.LabelFrame(sensor_frame, text="WASD")
        left.pack(side="left", fill="both", expand=True, padx=(0, 6))
        right = ttk.LabelFrame(sensor_frame, text="Arrow Keys")
        right.pack(side="left", fill="both", expand=True, padx=(6, 0))

        for key in ("W", "S", "A", "D"):
            self._live_row(left, key)
        for key in ("UP", "DOWN", "LEFT", "RIGHT"):
            self._live_row(right, key)

        axis_frame = ttk.Frame(live_card)
        axis_frame.pack(fill="x", pady=(4, 0))

        for label, key in (
            ("Left Stick X", "LX"), ("Left Stick Y", "LY"),
            ("Right Stick X", "RX"), ("Right Stick Y", "RY"),
            ("LT", "LT"), ("RT", "RT")
        ):
            card = ttk.LabelFrame(axis_frame, text=label, padding=8)
            card.pack(side="left", fill="both", expand=True, padx=3)
            ttk.Label(card, textvariable=self.axis_vars[key], style="Metric.TLabel",
                      width=7, anchor="center", font=("Consolas", 16, "bold")).pack(fill="x")

    def _status_row(self, parent, row, label, variable):
        ttk.Label(parent, text=label, width=30).grid(row=row, column=0, sticky="w", pady=3)
        ttk.Label(parent, textvariable=variable).grid(row=row, column=1, sticky="w", pady=3)

    def _live_row(self, parent, key):
        row = ttk.Frame(parent, padding=(8, 4))
        row.pack(fill="x")
        label = "DN" if key == "DOWN" else "LT" if key == "LEFT" else "RT" if key == "RIGHT" else key
        ttk.Label(row, text=label, style="Key.TLabel", width=7).pack(side="left")
        bar = ttk.Progressbar(row, maximum=100, length=130)
        bar.pack(side="left", fill="x", expand=True, padx=6)
        value_label = ttk.Label(row, textvariable=self.live_vars[key], width=7, anchor="e", font=("Consolas", 9))
        value_label.pack(side="right")
        setattr(self, f"bar_{key}", bar)

    def _build_mapping_tab(self):
        tab = self.mapping_tab

        ttk.Label(tab, text="Edit the output assigned to each physical key.").pack(anchor="w")
        ttk.Label(
            tab,
            text="Changes apply to the selected profile and are saved to config.json.",
            style="Subtitle.TLabel"
        ).pack(anchor="w", pady=(2, 12))

        selector = ttk.Frame(tab)
        selector.pack(fill="x", pady=(0, 10))
        ttk.Label(selector, text="Profile:").pack(side="left")
        self.mapping_profile = ttk.Combobox(selector, state="readonly", width=24)
        self.mapping_profile.pack(side="left", padx=8)
        self.mapping_profile.bind("<<ComboboxSelected>>", self._on_mapping_profile_selected)

        groups = ttk.LabelFrame(tab, text="Input Groups", style="Card.TLabelframe")
        groups.pack(fill="x", pady=(0, 10))
        self.wasd_check = ttk.Checkbutton(
            groups, text="Enable WASD · Left Stick", variable=self.wasd_enabled_var,
            command=self._save_input_groups
        )
        self.wasd_check.pack(side="left", padx=(4, 18), pady=4)
        self.arrows_check = ttk.Checkbutton(
            groups, text="Enable Arrow Keys · Right Stick", variable=self.arrows_enabled_var,
            command=self._save_input_groups
        )
        self.arrows_check.pack(side="left", padx=4, pady=4)
        ttk.Label(groups, text="Disabled groups pass through as normal keyboard input.",
                  style="Subtitle.TLabel").pack(side="right", padx=6)

        grid = ttk.Frame(tab)
        grid.pack(fill="x")

        ttk.Label(grid, text="Physical Input", style="Key.TLabel").grid(row=0, column=0, sticky="w", padx=8, pady=8)
        ttk.Label(grid, text="Xbox Output", style="Key.TLabel").grid(row=0, column=1, sticky="w", padx=8, pady=8)

        for index, key in enumerate(INPUTS, 1):
            ttk.Label(grid, text=key, style="Key.TLabel", width=18).grid(
                row=index, column=0, sticky="w", padx=8, pady=5
            )
            variable = tk.StringVar()
            combo = ttk.Combobox(
                grid, textvariable=variable, values=OUTPUT_CHOICES,
                state="readonly", width=22
            )
            combo.grid(row=index, column=1, sticky="w", padx=8, pady=5)
            self.mapping_vars[key] = variable

        buttons = ttk.Frame(tab)
        buttons.pack(fill="x", pady=18)
        ttk.Button(buttons, text="Save Mapping", command=self._save_mapping).pack(side="left")
        ttk.Button(buttons, text="Reset Profile", command=self._reset_profile).pack(side="left", padx=8)

        sensitivity = ttk.LabelFrame(tab, text="Analog Sensitivity · Smooth", style="Card.TLabelframe")
        sensitivity.pack(fill="x", pady=(4, 10))
        ttk.Label(sensitivity, text="1 = slowest / deepest press  ·  100 = fastest / shortest press").pack(anchor="w")
        sensitivity_row = ttk.Frame(sensitivity)
        sensitivity_row.pack(fill="x", pady=(6, 0))
        self.sensitivity_scale = ttk.Scale(
            sensitivity_row, from_=1, to=100, orient="horizontal",
            command=self._on_sensitivity_changed
        )
        self.sensitivity_scale.set(self.sensitivity_var.get())
        self.sensitivity_scale.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self.sensitivity_value_label = ttk.Label(sensitivity_row, text=str(self.sensitivity_var.get()), width=6)
        self.sensitivity_value_label.pack(side="right")
        ttk.Button(sensitivity, text="Save Sensitivity", command=self._save_sensitivity).pack(anchor="e", pady=(6, 0))

        scanner = ttk.LabelFrame(tab, text="Automatic Key + Analog Scan", style="Card.TLabelframe")
        scanner.pack(fill="x", pady=(0, 10))
        ttk.Label(scanner, text="Scans only enabled groups. Press each requested key; the scanner identifies its key code and analog sensor position.").pack(anchor="w")
        scan_row = ttk.Frame(scanner)
        scan_row.pack(fill="x", pady=(7, 0))
        self.scan_button = ttk.Button(scan_row, text="Scan Keys + Analog", command=self._start_scan)
        self.scan_button.pack(side="left")
        self.scan_cancel_button = ttk.Button(scan_row, text="Cancel", command=self._cancel_scan, state="disabled")
        self.scan_cancel_button.pack(side="left", padx=8)
        ttk.Label(scan_row, textvariable=self.scan_status_var, width=54, anchor="w").pack(side="left", padx=12)

        note = (
            "Outputs: RT/LT = analog triggers • LB/RB/A/B/X/Y = digital buttons\n"
            "LS/RS = left/right analog stick axes. '+' and '-' indicate direction."
        )
        ttk.Label(tab, text=note, style="Subtitle.TLabel").pack(anchor="w", pady=(6, 0))

    def _on_sensitivity_changed(self, value):
        current = max(1, min(100, int(round(float(value)))))
        self.sensitivity_var.set(current)
        self.sensitivity_value_label.configure(text=f"{current:3d}")
        # Apply immediately, including while the virtual controller is running.
        self.runtime_sensitivity["value"] = current
        self.config_data["analog_sensitivity"] = current
        try:
            self._persist_config()
        except Exception as exc:
            self.status_var.set(f"Sensitivity save error: {exc}")

    def _save_input_groups(self):
        self.config_data["enabled_groups"] = {
            "wasd": bool(self.wasd_enabled_var.get()),
            "arrows": bool(self.arrows_enabled_var.get()),
        }
        self._persist_config()

    def _enabled_inputs(self):
        enabled = []
        if self.wasd_enabled_var.get():
            enabled.extend(("W", "S", "A", "D"))
        if self.arrows_enabled_var.get():
            enabled.extend(("UP", "DOWN", "LEFT", "RIGHT"))
        return enabled

    def _save_sensitivity(self):
        self.config_data["analog_sensitivity"] = int(self.sensitivity_var.get())
        self.runtime_sensitivity["value"] = int(self.sensitivity_var.get())
        self._persist_config()
        messagebox.showinfo("Sensitivity saved", "Sensitivity saved and applied immediately.")

    def _start_scan(self):
        if self.running:
            messagebox.showwarning("Controller running", "Stop the controller before scanning.")
            return
        if self.scan_thread and self.scan_thread.is_alive():
            return
        self.scan_inputs = self._enabled_inputs()
        if not self.scan_inputs:
            messagebox.showwarning("No input groups", "Enable WASD or Arrow Keys before scanning.")
            return
        self.scan_cancel.clear()
        self.scan_button.configure(state="disabled")
        self.scan_cancel_button.configure(state="normal")
        self.scan_status_var.set("Initializing scanner...")
        self.scan_thread = threading.Thread(target=self._scan_worker, daemon=True)
        self.scan_thread.start()

    def _cancel_scan(self):
        self.scan_cancel.set()
        self.scan_status_var.set("Cancelling...")

    def _scan_worker(self):
        client = None
        sensor = None
        try:
            # This scanner currently supports the AJAZZ raw-row HID protocol.
            candidates = [d for d in hid.enumerate()
                          if d.get("usage_page") == 0xFF1B and d.get("usage") == 0x0091]
            if not candidates:
                raise RuntimeError(
                    "No compatible analog sensor interface was found. This build currently "
                    "decodes the AJAZZ raw-row protocol; other Hall Effect models need a device adapter."
                )
            chosen = candidates[0]
            sensor = hid.device()
            sensor.open_path(chosen["path"])
            sensor.set_nonblocking(True)
            sensor.write(list(RAW_ROWS_ON) + [0] * 57)

            client = Client()
            client.initialize()
            devices = client.devices()
            vendor_id = int(chosen.get("vendor_id", 0))
            product_id = int(chosen.get("product_id", 0))
            hardware_prefix = f"VID_{vendor_id:04X}&PID_{product_id:04X}"
            tokens = {
                item.token for item in devices
                if hardware_prefix in normalize_hardware_id(getattr(item, "hardware_id", ""))
            }
            if not tokens:
                raise RuntimeError(
                    "The analog HID device was found, but Interceptor could not match its physical keyboard. "
                    "Check that the keyboard is associated with Interceptor and try again."
                )

            found_sensors = {}
            found_codes = {}
            display = {"UP": "↑", "DOWN": "↓", "LEFT": "←", "RIGHT": "→"}

            scan_inputs = list(self.scan_inputs)
            for index, key_name in enumerate(scan_inputs):
                if self.scan_cancel.is_set():
                    break
                shown = display.get(key_name, key_name)
                self.ui_queue.put(("scan_status", f"{index + 1}/{len(scan_inputs)} · Release all keys, then press and hold {shown}"))
                baseline = sample_matrix(sensor, 0.30)
                press_code = None
                press_started = None
                pressed_matrix = {}
                completed = False
                deadline = time.monotonic() + 20.0

                while time.monotonic() < deadline and not self.scan_cancel.is_set():
                    batch = client.receive(timeout=100)
                    for event in batch:
                        if event.kind == "keyboard" and event.token in tokens:
                            state = event.state
                            code = state.get("scan_code")
                            flags = int(state.get("flags", 0))
                            is_release = bool(flags & 0x01)
                            if code is not None and press_code is None and not is_release:
                                press_code = int(code)
                                press_started = time.monotonic()
                                self.ui_queue.put(("scan_status", f"{shown} detected · keep holding..."))
                            elif code is not None and press_code == int(code) and is_release:
                                held = time.monotonic() - press_started
                                if held >= 0.18:
                                    completed = True
                                else:
                                    press_code = None
                                    press_started = None
                                    pressed_matrix = {}
                                    self.ui_queue.put(("scan_status", f"{shown} press too short · try again"))
                        # Pass all captured keyboard events through unchanged.
                    if press_code is not None and not completed:
                        current = sample_matrix(sensor, 0.10)
                        for cell, value in current.items():
                            if cell not in pressed_matrix or value < pressed_matrix[cell]:
                                pressed_matrix[cell] = value
                    if batch:
                        client.send(batch)
                    if completed:
                        break

                if not completed or press_code is None:
                    if self.scan_cancel.is_set():
                        break
                    raise RuntimeError(f"Timed out while scanning {shown}. Please retry the scan.")

                sensor_config = detect_changed_cell(baseline, pressed_matrix)
                if sensor_config is None:
                    raise RuntimeError(
                        f"Detected keyboard key {press_code} for {shown}, but no analog sensor change was found. "
                        "The key may not be supported by this sensor protocol."
                    )
                found_codes[key_name] = press_code
                found_sensors[key_name] = sensor_config
                self.ui_queue.put(("scan_status", f"Detected {shown} · scan {press_code} · sensor {sensor_config['row']}:{sensor_config['col']}"))

            if not self.scan_cancel.is_set() and len(found_codes) == len(scan_inputs):
                saved_codes = dict(self.config_data.get("blocked_scan_codes", {}))
                saved_sensors = dict(self.config_data.get("key_sensors", {}))
                saved_codes.update(found_codes)
                saved_sensors.update(found_sensors)
                self.config_data["blocked_scan_codes"] = saved_codes
                self.config_data["key_sensors"] = saved_sensors
                self.config_data["sensor_device"] = {
                    "vid": vendor_id, "pid": product_id,
                    "usage_page": int(chosen.get("usage_page", 0xFF1B)),
                    "usage": int(chosen.get("usage", 0x0091)),
                }
                save_config(self.config_data)
                self.ui_queue.put(("scan_done", "Scan complete. Key codes and analog sensor positions saved."))
            else:
                self.ui_queue.put(("scan_status", "Scan cancelled"))
        except Exception as exc:
            self.ui_queue.put(("scan_error", str(exc)))
        finally:
            if sensor:
                try:
                    sensor.write(list(RAW_ROWS_OFF) + [0] * 62)
                    sensor.close()
                except Exception:
                    pass
            if client:
                try:
                    client.close()
                except Exception:
                    pass
            self.ui_queue.put(("scan_finished", None))

    def _build_profiles_tab(self):
        tab = self.profiles_tab

        ttk.Label(tab, text="Manage controller profiles", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            tab,
            text="Create separate mappings for different games or control schemes.",
            style="Subtitle.TLabel"
        ).pack(anchor="w", pady=(3, 14))

        self.profile_list = tk.Listbox(tab, height=12, exportselection=False)
        self.profile_list.pack(fill="both", expand=True)

        buttons = ttk.Frame(tab)
        buttons.pack(fill="x", pady=12)
        ttk.Button(buttons, text="Create Custom Profile", command=self._create_profile).pack(side="left")
        ttk.Button(buttons, text="Delete Selected", command=self._delete_profile).pack(side="left", padx=8)
        ttk.Button(buttons, text="Set Active", command=self._activate_list_profile).pack(side="left")

    # -----------------------------------------------------
    # PROFILE / MAPPING UI
    # -----------------------------------------------------

    def _refresh_profile_list(self):
        names = list(self.config_data["profiles"].keys())
        self.dashboard_profile["values"] = names
        self.mapping_profile["values"] = names
        if self.selected_profile.get() not in names:
            self.selected_profile.set(names[0])
        self.mapping_profile.set(self.selected_profile.get())
        self.profile_label_var.set(self.selected_profile.get())

        self.profile_list.delete(0, tk.END)
        for name in names:
            suffix = "  (active)" if name == self.selected_profile.get() else ""
            self.profile_list.insert(tk.END, name + suffix)

    def _on_profile_selected(self, _event=None):
        name = self.selected_profile.get()
        if name not in self.config_data["profiles"]:
            return
        self.config_data["active_profile"] = name
        self.profile_label_var.set(name)
        self.mapping_profile.set(name)
        self._load_mapping_editor()
        self._persist_config()

    def _on_mapping_profile_selected(self, _event=None):
        name = self.mapping_profile.get()
        if name in self.config_data["profiles"]:
            self.selected_profile.set(name)
            self.profile_label_var.set(name)
            self._load_mapping_editor()

    def _load_mapping_editor(self):
        name = self.mapping_profile.get() or self.selected_profile.get()
        mapping = self.config_data["profiles"].get(name, {})
        for key, variable in self.mapping_vars.items():
            variable.set(mapping.get(key, "NONE"))

    def _save_mapping(self):
        name = self.mapping_profile.get()
        if name not in self.config_data["profiles"]:
            return

        self.config_data["profiles"][name] = {
            key: variable.get() for key, variable in self.mapping_vars.items()
        }
        self.config_data["active_profile"] = name
        self.selected_profile.set(name)
        self.profile_label_var.set(name)
        self._persist_config()
        self._refresh_profile_list()
        messagebox.showinfo("Mapping saved", f"Mapping for '{name}' has been saved.")

    def _reset_profile(self):
        name = self.mapping_profile.get()
        if not messagebox.askyesno("Reset profile", f"Reset '{name}' to its default mapping?"):
            return

        defaults = DEFAULT_CONFIG["profiles"].get(name)
        if defaults is None:
            defaults = DEFAULT_CONFIG["profiles"]["Flight"]
        self.config_data["profiles"][name] = dict(defaults)
        self._load_mapping_editor()
        self._persist_config()

    def _create_profile(self):
        name = simpledialog.askstring("Create profile", "Enter a name for the new profile:", parent=self.root)
        if not name:
            return
        name = name.strip()
        if not name:
            return
        if name in self.config_data["profiles"]:
            messagebox.showerror("Profile exists", "A profile with that name already exists.")
            return

        source = self.selected_profile.get()
        self.config_data["profiles"][name] = dict(self.config_data["profiles"][source])
        self.config_data["active_profile"] = name
        self.selected_profile.set(name)
        self._refresh_profile_list()
        self._load_mapping_editor()
        self._persist_config()

    def _delete_profile(self):
        selection = self.profile_list.curselection()
        if not selection:
            messagebox.showinfo("Select profile", "Select a profile to delete.")
            return
        name = self.profile_list.get(selection[0]).replace("  (active)", "")
        if len(self.config_data["profiles"]) <= 1:
            messagebox.showwarning("Cannot delete", "At least one profile must remain.")
            return
        if not messagebox.askyesno("Delete profile", f"Delete profile '{name}'?"):
            return

        del self.config_data["profiles"][name]
        if self.selected_profile.get() == name:
            self.selected_profile.set(next(iter(self.config_data["profiles"])))
        self.config_data["active_profile"] = self.selected_profile.get()
        self._refresh_profile_list()
        self._load_mapping_editor()
        self._persist_config()

    def _activate_list_profile(self):
        selection = self.profile_list.curselection()
        if not selection:
            return
        name = self.profile_list.get(selection[0]).replace("  (active)", "")
        self.selected_profile.set(name)
        self.config_data["active_profile"] = name
        self.profile_label_var.set(name)
        self.mapping_profile.set(name)
        self._load_mapping_editor()
        self._refresh_profile_list()
        self._persist_config()

    def _persist_config(self):
        try:
            self.config_data["active_profile"] = self.selected_profile.get()
            save_config(self.config_data)
        except Exception as exc:
            messagebox.showerror("Save failed", str(exc))

    # -----------------------------------------------------
    # START / STOP CONTROLLER WORKER
    # -----------------------------------------------------

    def start_controller(self):
        if self.running:
            return

        profile = self.selected_profile.get()
        if profile not in self.config_data["profiles"]:
            messagebox.showerror("Profile error", "Select a valid profile.")
            return

        self._persist_config()
        mapping = dict(self.config_data["profiles"][profile])
        sensor_config = {key: dict(value) for key, value in KEY_CONFIG.items()}
        for key, value in self.config_data.get("key_sensors", {}).items():
            if key in sensor_config and isinstance(value, dict):
                sensor_config[key] = dict(value)
        self.runtime_sensitivity["value"] = int(self.sensitivity_var.get())
        sensor_device = dict(self.config_data.get("sensor_device", DEFAULT_CONFIG["sensor_device"]))
        enabled_keys = set(self._enabled_inputs())
        blocked_scan_codes = {
            key: int(value) for key, value in self.config_data.get("blocked_scan_codes", {}).items()
            if key in enabled_keys
        }
        if not enabled_keys:
            messagebox.showwarning("No input groups", "Enable WASD or Arrow Keys before starting.")
            return

        self.stop_event = threading.Event()
        self.runtime_errors = queue.Queue()
        self.running = True

        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.wasd_check.configure(state="disabled")
        self.arrows_check.configure(state="disabled")
        self.status_var.set("Starting...")
        self.sensor_var.set("Connecting...")
        self.interceptor_var.set("Initializing...")
        self._clear_live_values()

        self.worker_thread = threading.Thread(
            target=self._controller_worker,
            args=(profile, mapping, self.stop_event, sensor_config, self.runtime_sensitivity, blocked_scan_codes, sensor_device, enabled_keys),
            daemon=True
        )
        self.worker_thread.start()

    def stop_controller(self):
        if self.running:
            self.status_var.set("Stopping...")
            self.stop_button.configure(state="disabled")
            self.stop_event.set()

    def _controller_worker(self, profile, mapping, stop_event, sensor_config, runtime_sensitivity, blocked_scan_codes, sensor_device, enabled_keys):
        hid_device = None
        gamepad = None
        interceptor = None
        blocker_thread = None
        raw_enabled = False
        blocker_errors = queue.Queue()

        try:
            # Interceptor capture
            interceptor = Client()
            capture = interceptor.initialize()
            devices = interceptor.devices()

            hardware_prefix = f"VID_{int(sensor_device['vid']):04X}&PID_{int(sensor_device['pid']):04X}"
            target_tokens = {
                item.token for item in devices
                if hardware_prefix in normalize_hardware_id(getattr(item, "hardware_id", ""))
            }

            if not target_tokens:
                raise RuntimeError("Selected analog keyboard was not found in Interceptor")

            self.ui_queue.put(("status", ("interceptor", f"Ready ({len(target_tokens)} device)")))

            blocker_thread = threading.Thread(
                target=blocker_loop,
                args=(interceptor, target_tokens, stop_event, blocked_scan_codes, enabled_keys, blocker_errors, self.ui_queue),
                daemon=True
            )
            blocker_thread.start()

            # Sensor HID
            hid_devices = hid.enumerate(int(sensor_device["vid"]), int(sensor_device["pid"]))
            target = next(
                (item for item in hid_devices
                 if item.get("usage_page") == int(sensor_device["usage_page"])
                 and item.get("usage") == int(sensor_device["usage"])),
                None
            )
            if target is None:
                raise RuntimeError("No compatible Hall Effect analog sensor interface was found")

            hid_device = hid.device()
            hid_device.open_path(target["path"])
            hid_device.set_nonblocking(True)

            hid_device.write(list(RAW_ROWS_ON) + [0] * 57)
            raw_enabled = True

            gamepad = vg.VX360Gamepad()

            self.ui_queue.put(("status", ("sensor", "Connected (Analog HID)")))
            self.ui_queue.put(("status", ("main", f"Running — {profile}")))

            latest_adc = {}
            filtered = {key: 0.0 for key in INPUTS}
            button_states = {name: False for name in BUTTON_OUTPUTS}
            last_ui_update = 0.0

            while not stop_event.is_set():
                if not blocker_errors.empty():
                    raise RuntimeError(blocker_errors.get())

                reports = hid_device.read(64)
                if reports:
                    report = bytes(reports)
                    for key, key_sensor_config in sensor_config.items():
                        if key not in enabled_keys:
                            continue
                        adc = read_adc(report, key_sensor_config)
                        if adc is not None:
                            latest_adc[key] = adc

                for key in INPUTS:
                    if key not in enabled_keys:
                        filtered[key] = 0.0
                        continue
                    key_sensor_config = sensor_config[key]
                    if key not in latest_adc:
                        continue
                    position = normalize_adc(latest_adc[key], key_sensor_config)
                    position = apply_deadzone(position, key_sensor_config["deadzone"])
                    position = apply_smooth_response(position, runtime_sensitivity["value"])
                    filtered[key] += EMA_ALPHA * (position - filtered[key])

                active_mapping = {key: value for key, value in mapping.items() if key in enabled_keys}
                outputs = build_outputs(filtered, active_mapping)

                gamepad.left_trigger_float(value_float=outputs["LT"])
                gamepad.right_trigger_float(value_float=outputs["RT"])
                gamepad.left_joystick_float(
                    x_value_float=outputs["LS"][0],
                    y_value_float=outputs["LS"][1]
                )
                gamepad.right_joystick_float(
                    x_value_float=outputs["RS"][0],
                    y_value_float=outputs["RS"][1]
                )

                for name, button in BUTTON_OUTPUTS.items():
                    pressed = outputs["BUTTONS"][name]
                    if button_states[name] != pressed:
                        if pressed:
                            gamepad.press_button(button=button)
                        else:
                            gamepad.release_button(button=button)
                        button_states[name] = pressed

                gamepad.update()

                now = time.monotonic()
                if now - last_ui_update >= 1.0 / 30.0:
                    self.ui_queue.put(("live", (dict(filtered), outputs)))
                    last_ui_update = now
                time.sleep(UPDATE_INTERVAL)

        except Exception as exc:
            self.ui_queue.put(("error", str(exc)))

        finally:
            stop_event.set()

            if blocker_thread:
                blocker_thread.join(timeout=1.5)

            if hid_device:
                if raw_enabled:
                    try:
                        hid_device.write(list(RAW_ROWS_OFF) + [0] * 62)
                    except Exception:
                        pass
                try:
                    hid_device.close()
                except Exception:
                    pass

            if gamepad:
                try:
                    gamepad.reset()
                except Exception:
                    pass

            if interceptor:
                try:
                    interceptor.close()
                except Exception:
                    pass

            self.ui_queue.put(("stopped", None))

    # -----------------------------------------------------
    # UI UPDATE / SHUTDOWN
    # -----------------------------------------------------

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
                        getattr(self, f"bar_{key}")["value"] = values[key] * 100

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
                    messagebox.showinfo("Scan complete", payload)

                elif kind == "scan_error":
                    self.scan_status_var.set("Scan failed")
                    messagebox.showerror("Scan failed", payload)

                elif kind == "scan_finished":
                    self.scan_button.configure(state="normal")
                    self.scan_cancel_button.configure(state="disabled")

                elif kind == "error":
                    self.status_var.set("Error")
                    messagebox.showerror("Controller error", payload)

                elif kind == "stopped":
                    self.running = False
                    self.status_var.set("Stopped")
                    self.start_button.configure(state="normal")
                    self.stop_button.configure(state="disabled")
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
            script = str(Path(__file__).resolve())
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


def main():
    if not ensure_admin():
        return
    root = tk.Tk()
    ControllerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
