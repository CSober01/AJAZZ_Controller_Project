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

class ControllerMixin(object):
    def _initialize_virtual_controller_async(self):
        self.virtual_controller_thread = threading.Thread(
            target=self._virtual_controller_initialization_worker,
            name="VirtualControllerInit",
            daemon=True,
        )
        self.virtual_controller_thread.start()

    def _virtual_controller_initialization_worker(self):
        attempt = 0
        retry_delay = 1.0

        while not self.virtual_controller_shutdown.is_set():
            attempt += 1
            gamepad = None
            try:
                gamepad = vg.VX360Gamepad()
                gamepad.reset()
                gamepad.update()

                if self.virtual_controller_shutdown.is_set():
                    # vgamepad removes the target when the gamepad object is destroyed.
                    gamepad = None
                    return

                self.virtual_gamepad = gamepad
                self.virtual_controller_ready = True
                self.ui_queue.put(("virtual_status", "Connected"))
                return

            except Exception as exc:
                self.virtual_controller_error = str(exc)
                if gamepad is not None:
                    try:
                        gamepad.reset()
                        gamepad.update()
                    except Exception:
                        pass
                    # Drop the failed target before the next connection attempt.
                    gamepad = None

                self.ui_queue.put((
                    "virtual_status",
                    f"Connecting · retry {attempt}",
                ))
                self.virtual_controller_shutdown.wait(retry_delay)
                retry_delay = min(retry_delay * 1.5, 5.0)

    def _unplug_virtual_controller(self):
        gamepad = getattr(self, "virtual_gamepad", None)
        if gamepad is None:
            return

        try:
            gamepad.reset()
            gamepad.update()
        except Exception:
            pass

        # VX360Gamepad releases its ViGEm target from __del__ when references are dropped.
        self.virtual_gamepad = None
        self.virtual_controller_ready = False

    def start_controller(self):
        if self.running:
            return

        if not self.virtual_controller_ready or self.virtual_gamepad is None:
            status = getattr(self, "virtual_controller_status_var", None)
            detail = status.get() if status is not None else "Connecting to ViGEmBus"
            self._show_dialog(
                "Virtual Controller not ready",
                f"Virtual Xbox controller is not connected yet. Current status: {detail}.",
                "warning",
            )
            return

        profile = self.selected_profile.get()
        if profile not in self.config_data["profiles"]:
            self._show_dialog("Profile error", "Select a valid profile.", "error")
            return

        enabled_keys = set(self._enabled_inputs())
        if not enabled_keys:
            self._show_dialog("No input groups", "Enable WASD or Arrow Keys before starting.", "warning")
            return

        if not self._has_complete_scan():
            self._update_primary_action()
            missing = self._missing_scan_inputs()
            details = ", ".join(missing) if missing else "keyboard device information"
            self._show_dialog(
                "Scan required",
                f"Automatic Scan is required before starting. Missing: {details}.",
                "warning"
            )
            return

        self._persist_config()
        mapping = dict(self.config_data["profiles"][profile])
        sensor_config = {
            key: dict(self.config_data["key_sensors"][key])
            for key in enabled_keys
        }
        self.runtime_sensitivity["value"] = int(self.sensitivity_var.get())
        sensor_device = dict(self.config_data["sensor_device"])
        blocked_scan_codes = {
            key: int(self.config_data["blocked_scan_codes"][key])
            for key in enabled_keys
        }

        self.stop_event = threading.Event()
        self.runtime_errors = queue.Queue()
        self.running = True

        self.start_button.configure(
            text="Stop",
            command=self.stop_controller,
            state="normal",
        )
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
            self.start_button.configure(
                text="Stopping...",
                command=self.stop_controller,
                state="disabled",
            )
            self.stop_event.set()


    def _controller_worker(self, profile, mapping, stop_event, sensor_config, runtime_sensitivity, blocked_scan_codes, sensor_device, enabled_keys):
        hid_device = None
        gamepad = self.virtual_gamepad
        interceptor = None
        blocker_thread = None
        raw_enabled = False
        blocker_errors = queue.Queue()

        try:
            # Interceptor capture
            from core.interceptor import (
                create_initialized_client,
                wait_for_matching_devices,
            )
            interceptor = create_initialized_client(Client, attempts=2)
            target_tokens = wait_for_matching_devices(
                interceptor,
                sensor_device["vid"],
                sensor_device["pid"],
                timeout=12.0,
                interval=0.25,
                stop_event=stop_event,
            )

            if stop_event.is_set():
                return
            if not target_tokens:
                raise RuntimeError(
                    "The keyboard did not appear in Interceptor after waiting 12 seconds. "
                    "Check the Interceptor driver and USB connection, then try again."
                )

            self.ui_queue.put(("status", ("interceptor", f"Ready ({len(target_tokens)} device)")))

            blocker_thread = threading.Thread(
                target=blocker_loop,
                args=(interceptor, target_tokens, stop_event, blocked_scan_codes, enabled_keys, blocker_errors, self.ui_queue),
                daemon=True
            )
            blocker_thread.start()

            # Sensor HID
            target = None
            sensor_deadline = time.monotonic() + 8.0
            while not stop_event.is_set() and time.monotonic() < sensor_deadline:
                hid_devices = hid.enumerate(
                    int(sensor_device["vid"]),
                    int(sensor_device["pid"])
                )
                target = next(
                    (item for item in hid_devices
                     if item.get("usage_page") == int(sensor_device["usage_page"])
                     and item.get("usage") == int(sensor_device["usage"])),
                    None
                )
                if target is not None:
                    break
                time.sleep(0.25)

            if stop_event.is_set():
                return
            if target is None:
                raise RuntimeError(
                    "The analog sensor interface was not found after waiting 8 seconds."
                )

            hid_device = hid.device()
            hid_device.open_path(target["path"])
            hid_device.set_nonblocking(True)

            hid_device.write(list(RAW_ROWS_ON) + [0] * 57)
            raw_enabled = True

            if gamepad is None:
                raise RuntimeError("Virtual Xbox controller is not connected.")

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
                    gamepad.update()
                except Exception:
                    pass

            if interceptor:
                try:
                    interceptor.close()
                except Exception:
                    pass

            self.ui_queue.put(("stopped", None))

