import json
import math
from copy import deepcopy

from app.constants import CONFIG_PATH, DEFAULT_CONFIG, INPUTS, OUTPUT_CHOICES


def save_config(data):
    """Save configuration safely using a temporary file."""
    temp_path = CONFIG_PATH.with_suffix(".tmp")
    with temp_path.open("w", encoding="utf-8") as file:
        json.dump(data, file, indent=4, ensure_ascii=False)
    temp_path.replace(CONFIG_PATH)


def _normalize_sensor_config(sensor):
    if not isinstance(sensor, dict):
        return None
    try:
        row = int(sensor["row"])
        col = int(sensor["col"])
        released = int(sensor["released"])
        pressed = int(sensor["pressed"])
        deadzone = float(sensor.get("deadzone", 0.04))
        if not math.isfinite(deadzone):
            return None
        if not (0 <= row <= 255 and 0 <= col <= 28):
            return None
        if released <= pressed or not 0.0 <= deadzone < 1.0:
            return None
        return {
            "row": row,
            "col": col,
            "released": released,
            "pressed": pressed,
            "deadzone": deadzone,
        }
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def _positive_int(value):
    if isinstance(value, bool):
        return None
    try:
        result = int(value)
        return result if result > 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def load_config():
    defaults = deepcopy(DEFAULT_CONFIG)
    if not CONFIG_PATH.exists():
        save_config(defaults)
        return defaults

    try:
        with CONFIG_PATH.open("r", encoding="utf-8") as file:
            data = json.load(file)
        if not isinstance(data, dict):
            raise ValueError("Config root must be an object")

        profiles = data.get("profiles")
        if not isinstance(profiles, dict):
            profiles = {}
        for name, default_mapping in defaults["profiles"].items():
            if name not in profiles or not isinstance(profiles[name], dict):
                profiles[name] = deepcopy(default_mapping)
            mapping = profiles[name]
            for key in INPUTS:
                value = mapping.get(key, default_mapping.get(key, "NONE"))
                if value not in OUTPUT_CHOICES:
                    value = default_mapping.get(key, "NONE")
                mapping[key] = value
        data["profiles"] = profiles

        if data.get("active_profile") not in profiles:
            data["active_profile"] = next(iter(profiles))

        groups = data.get("enabled_groups")
        if not isinstance(groups, dict):
            groups = {}

        def read_bool(value, default=True):
            return value if isinstance(value, bool) else default

        data["enabled_groups"] = {
            "wasd": read_bool(groups.get("wasd"), True),
            "arrows": read_bool(groups.get("arrows"), True),
        }

        try:
            sensitivity = int(data.get("analog_sensitivity", 50))
        except (TypeError, ValueError, OverflowError):
            sensitivity = 50
        data["analog_sensitivity"] = max(1, min(100, sensitivity))

        # Calibration is trusted only after an explicit successful scan.
        scan_completed = data.get("scan_completed") is True
        sensors = data.get("key_sensors")
        scan_codes = data.get("blocked_scan_codes")
        device = data.get("sensor_device")
        normalized_sensors = {}
        valid_scan_codes = {}
        normalized_device = {}

        if scan_completed:
            if isinstance(sensors, dict):
                for key in INPUTS:
                    normalized = _normalize_sensor_config(sensors.get(key))
                    if normalized is not None:
                        normalized_sensors[key] = normalized

            if isinstance(scan_codes, dict):
                for key in INPUTS:
                    code = _positive_int(scan_codes.get(key))
                    if code is not None:
                        valid_scan_codes[key] = code

            if isinstance(device, dict):
                for field in ("vid", "pid", "usage_page", "usage"):
                    value = _positive_int(device.get(field))
                    if value is not None:
                        normalized_device[field] = value

            if len(normalized_device) != 4:
                scan_completed = False
                normalized_sensors = {}
                valid_scan_codes = {}
                normalized_device = {}

        # Legacy config files have no scan_completed marker. Their previous
        # built-in calibration values are ignored so a fresh scan is required.
        data["scan_completed"] = scan_completed
        data["key_sensors"] = normalized_sensors if scan_completed else {}
        data["blocked_scan_codes"] = valid_scan_codes if scan_completed else {}
        data["sensor_device"] = normalized_device if scan_completed else {}
        return data

    except Exception as exc:
        from tkinter import messagebox
        messagebox.showwarning(
            "Config file",
            f"Could not read config.json:\n{exc}\n\n"
            "Built-in settings will be used. Automatic Scan is required before starting."
        )
        return defaults
