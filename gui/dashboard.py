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

class DashboardMixin(object):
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
            action_card, text="Scan Keys + Analog",
            style="Primary.TButton", command=self._start_scan
        )
        self.start_button.pack(fill="x", pady=(3, 6))
        self._update_primary_action()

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
