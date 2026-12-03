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

class ButtonMappingMixin(object):
    def _build_mapping_tab(self):
        tab = self.mapping_content

        self._page_heading(tab, "Button Mapping", "Assign each scanned keyboard key to a virtual Xbox output.")

        selector = ttk.Frame(tab)
        selector.pack(fill="x", pady=(0, 10))
        ttk.Label(selector, text="Profile:").pack(side="left")
        self.mapping_profile = ttk.Combobox(selector, state="readonly", width=24)
        self.mapping_profile.pack(side="left", padx=8)
        self.mapping_profile.bind("<<ComboboxSelected>>", self._on_mapping_profile_selected)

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

        scanner = ttk.LabelFrame(tab, text="Automatic Key + Analog Scan", style="Card.TLabelframe")
        scanner.pack(fill="x", pady=(0, 10))
        ttk.Label(scanner, text="Scans only enabled groups. Press and hold each requested key until RELEASE KEY appears, then release it to finish that step.", style="CardMuted.TLabel", wraplength=720).pack(anchor="w", pady=(0, 4))
        scan_row = ttk.Frame(scanner, style="Card.TFrame")
        scan_row.pack(fill="x", pady=(7, 0))
        self.scan_button = ttk.Button(scan_row, text="Scan Keys + Analog", command=self._start_scan)
        self.scan_button.pack(side="left")
        self.scan_cancel_button = ttk.Button(scan_row, text="Cancel", command=self._cancel_scan, state="disabled")
        self.scan_cancel_button.pack(side="left", padx=8)
        ttk.Label(scan_row, textvariable=self.scan_status_var, style="Card.TLabel", anchor="w", wraplength=500).pack(
            side="left", fill="x", expand=True, padx=12
        )

        note = (
            "Outputs: RT/LT = analog triggers • LB/RB/A/B/X/Y = digital buttons\n"
            "LS/RS = left/right analog stick axes. '+' and '-' indicate direction."
        )
        ttk.Label(tab, text=note, style="Subtitle.TLabel").pack(anchor="w", pady=(6, 0))


    def _on_sensitivity_changed(self, value):
        current = max(1, min(100, int(round(float(value)))))

        self.sensitivity_var.set(current)
        if hasattr(self, "sensitivity_value_label"):
            self.sensitivity_value_label.configure(text=str(current))

        # Apply immediately without saving to config.
        self.runtime_sensitivity["value"] = current

        if hasattr(self, "sensitivity_value_badge"):
            self.sensitivity_value_badge.configure(text=str(current))


    def _save_input_groups(self):
        self.config_data["enabled_groups"] = {
            "wasd": bool(self.wasd_enabled_var.get()),
            "arrows": bool(self.arrows_enabled_var.get()),
        }
        self._persist_config()
        self._update_primary_action()



    def _missing_scan_inputs(self):
        sensors = self.config_data.get("key_sensors", {})
        scan_codes = self.config_data.get("blocked_scan_codes", {})
        missing = []
        for key in self._enabled_inputs():
            if not isinstance(sensors.get(key), dict) or scan_codes.get(key) is None:
                missing.append(key)
        return missing


    def _has_complete_scan(self):
        if self.config_data.get("scan_completed") is not True:
            return False
        if not self._enabled_inputs() or self._missing_scan_inputs():
            return False
        device = self.config_data.get("sensor_device", {})
        return isinstance(device, dict) and all(
            device.get(field) is not None
            for field in ("vid", "pid", "usage_page", "usage")
        )


    def _update_primary_action(self):
        button = getattr(self, "start_button", None)
        if button is None:
            return

        if self.running:
            button.configure(
                text="Stop",
                command=self.stop_controller,
                state="normal",
            )
            return

        if self.scan_active:
            button.configure(
                text="Scanning...",
                command=self._start_scan,
                state="disabled",
            )
            return

        if not self._enabled_inputs():
            button.configure(
                text="Enable an input group",
                command=self._start_scan,
                state="disabled",
            )
            return

        if not self._has_complete_scan():
            button.configure(
                text="Scan Keys + Analog",
                command=self._start_scan,
                state="normal",
            )
            return

        if not self.virtual_controller_ready:
            button.configure(
                text="Connecting Virtual Controller...",
                command=self.start_controller,
                state="disabled",
            )
            return

        button.configure(
            text="Start",
            command=self.start_controller,
            state="normal",
        )

    def _enabled_inputs(self):
        enabled = []
        if self.wasd_enabled_var.get():
            enabled.extend(("W", "S", "A", "D"))
        if self.arrows_enabled_var.get():
            enabled.extend(("UP", "DOWN", "LEFT", "RIGHT"))
        return enabled


    def _save_sensitivity(self):
        current = int(self.sensitivity_var.get())

        self.config_data["analog_sensitivity"] = current
        self.runtime_sensitivity["value"] = current

        try:
            self._persist_config()
            self._show_dialog("Sensitivity saved", "Sensitivity saved and applied immediately.")
        except Exception as exc:
            self._show_dialog("Save error", f"Could not save sensitivity:\n{exc}", "error")

    def _start_scan(self):
        if self.running:
            self._show_dialog("Controller running", "Stop the controller before scanning.", "warning")
            return
        if self.scan_thread and self.scan_thread.is_alive():
            return
        self.scan_inputs = self._enabled_inputs()
        if not self.scan_inputs:
            self._show_dialog("No input groups", "Enable WASD or Arrow Keys before scanning.", "warning")
            return
        self.scan_cancel.clear()
        self.scan_active = True
        self.scan_button.configure(state="disabled")
        self.scan_cancel_button.configure(state="normal")
        self.start_button.configure(state="disabled")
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

            vendor_id = int(chosen.get("vendor_id", 0))
            product_id = int(chosen.get("product_id", 0))
            from core.interceptor import (
                create_initialized_client,
                wait_for_matching_devices,
            )
            client = create_initialized_client(Client, attempts=2)
            tokens = wait_for_matching_devices(
                client,
                vendor_id,
                product_id,
                timeout=12.0,
                interval=0.25,
                stop_event=self.scan_cancel,
            )
            if self.scan_cancel.is_set():
                self.ui_queue.put(("scan_status", "Scan cancelled"))
                return
            if not tokens:
                raise RuntimeError(
                    "The analog HID device was found, but Interceptor could not match its physical keyboard "
                    "after waiting. Check the driver association and try again."
                )

            found_sensors = {}
            found_codes = {}
            display = {"UP": "↑", "DOWN": "↓", "LEFT": "←", "RIGHT": "→"}

            scan_inputs = list(self.scan_inputs)
            for index, key_name in enumerate(scan_inputs):
                if self.scan_cancel.is_set():
                    break

                shown = display.get(key_name, key_name)
                self.ui_queue.put((
                    "scan_status",
                    f"{index + 1}/{len(scan_inputs)} · Release all keys, then press and hold {shown}",
                ))

                baseline = sample_matrix(sensor, 0.30)
                press_code = None
                press_started = None
                pressed_matrix = {}
                sensor_config = None
                completed = False
                deadline = time.monotonic() + 20.0

                while time.monotonic() < deadline and not self.scan_cancel.is_set():
                    batch = client.receive(timeout=100)
                    release_seen = False

                    for event in batch:
                        if event.kind != "keyboard" or event.token not in tokens:
                            continue

                        state = event.state
                        code = state.get("scan_code")
                        if code is None:
                            continue

                        try:
                            code = int(code)
                        except (TypeError, ValueError):
                            continue

                        flags = int(state.get("flags", 0))
                        is_release = bool(flags & 0x01)

                        if press_code is None and not is_release:
                            press_code = code
                            press_started = time.monotonic()
                            pressed_matrix = {}
                            sensor_config = None
                            self.ui_queue.put((
                                "scan_status",
                                f"{shown} detected · keep holding...",
                            ))

                        elif press_code == code and is_release:
                            held = time.monotonic() - press_started
                            if held >= 0.18 and sensor_config is not None:
                                release_seen = True
                            else:
                                press_code = None
                                press_started = None
                                pressed_matrix = {}
                                sensor_config = None
                                self.ui_queue.put((
                                    "scan_status",
                                    f"{shown} released before scan was ready · press and hold again",
                                ))

                    # The scanner observes events but does not block them.
                    if batch:
                        client.send(batch)

                    if press_code is not None:
                        current = sample_matrix(sensor, 0.08)
                        for cell, value in current.items():
                            if cell not in pressed_matrix or value < pressed_matrix[cell]:
                                pressed_matrix[cell] = value

                        held = time.monotonic() - press_started
                        if held >= 0.18 and sensor_config is None:
                            sensor_config = detect_changed_cell(baseline, pressed_matrix)
                            if sensor_config is not None:
                                self.ui_queue.put((
                                    "scan_status",
                                    f"{shown} · RELEASE KEY",
                                ))

                        if release_seen:
                            completed = True
                            self.ui_queue.put((
                                "scan_status",
                                f"{shown} · DONE",
                            ))
                            break

                    if self.scan_cancel.is_set():
                        break

                if not completed:
                    if self.scan_cancel.is_set():
                        break
                    raise RuntimeError(
                        f"Timed out while scanning {shown}. Hold the key until RELEASE KEY appears, "
                        "then release it."
                    )

                if sensor_config is None or press_code is None:
                    raise RuntimeError(
                        f"Could not capture both keyboard and analog data for {shown}. Please scan again."
                    )

                found_codes[key_name] = press_code
                found_sensors[key_name] = sensor_config
                # Keep DONE visible briefly before moving to the next requested key.
                self.scan_cancel.wait(0.35)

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
                self.config_data["scan_completed"] = True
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

