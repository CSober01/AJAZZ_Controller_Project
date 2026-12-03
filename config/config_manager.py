
import json
import math
from copy import deepcopy
from tkinter import messagebox

from app.constants import (
    CONFIG_PATH,
    DEFAULT_CONFIG,
    INPUTS,
    OUTPUT_CHOICES,
)


def save_config(data):
    """Save configuration safely using a temporary file."""
    temp_path = CONFIG_PATH.with_suffix(".tmp")

    with temp_path.open("w", encoding="utf-8") as file:
        json.dump(data, file, indent=4, ensure_ascii=False)

    temp_path.replace(CONFIG_PATH)



import math

def _normalize_sensor_config(sensor):
    if not isinstance(sensor, dict):
        return None

    try:
        row = int(sensor["row"])
        col = int(sensor["col"])
        released = int(sensor["released"])
        pressed = int(sensor["pressed"])
        deadzone = float(sensor.get("deadzone", 0.04))

        if not all(math.isfinite(v) for v in (deadzone,)):
            return None

        if not (0 <= row <= 255 and 0 <= col <= 28):
            return None

        if released <= pressed:
            return None

        if not 0.0 <= deadzone < 1.0:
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

        # Profiles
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

        # Active profile
        active_profile = data.get("active_profile")

        if active_profile not in profiles:
            data["active_profile"] = next(iter(profiles))

        # Enabled input groups
        groups = data.get("enabled_groups")

        if not isinstance(groups, dict):
            groups = {}

        def _read_bool(value, default=True):
            if isinstance(value, bool):
                return value
            return default

        data["enabled_groups"] = {
            "wasd": _read_bool(groups.get("wasd"), True),
            "arrows": _read_bool(groups.get("arrows"), True),
        }

        # Analog sensitivity
        try:
            sensitivity = int(data.get("analog_sensitivity", 50))
        except (TypeError, ValueError):
            sensitivity = 50

        data["analog_sensitivity"] = max(1, min(100, sensitivity))

        # Key sensor calibration
        sensors = data.get("key_sensors")

        if not isinstance(sensors, dict):
            sensors = {}

        data["key_sensors"] = {}

        for key, sensor in sensors.items():
            if key not in INPUTS:
                continue

            normalized = _normalize_sensor_config(sensor)

            if normalized is not None:
                data["key_sensors"][key] = normalized

        # Keyboard scan codes
        scan_codes = data.get("blocked_scan_codes")

        if not isinstance(scan_codes, dict):
            scan_codes = {}

        valid_scan_codes = {}

        for key in INPUTS:
            value = scan_codes.get(
                key,
                defaults["blocked_scan_codes"].get(key)
            )

            try:
                value = int(value)
                if value > 0:
                    valid_scan_codes[key] = value
            except (TypeError, ValueError):
                continue

        data["blocked_scan_codes"] = valid_scan_codes

        # Sensor device
        device = data.get("sensor_device")

        if not isinstance(device, dict):
            device = {}

        data["sensor_device"] = {
            "vid": device.get("vid", defaults["sensor_device"]["vid"]),
            "pid": device.get("pid", defaults["sensor_device"]["pid"]),
            "usage_page": device.get(
                "usage_page", defaults["sensor_device"]["usage_page"]
            ),
            "usage": device.get(
                "usage", defaults["sensor_device"]["usage"]
            ),
        }

        return data

    except Exception as exc:
        messagebox.showwarning(
            "Config file",
            f"Could not read config.json:\n{exc}\n\n"
            "Built-in defaults will be used."
        )

        return defaults
