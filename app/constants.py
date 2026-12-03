import sys
from pathlib import Path
import vgamepad as vg


if getattr(sys, "frozen", False):
    APP_ROOT = Path(sys.executable).resolve().parent
else:
    APP_ROOT = Path(__file__).resolve().parents[1]


CONFIG_PATH = APP_ROOT / "config.json"

APP_TITLE = "AJAZZ Analog Controller"


# CONFIG_PATH is resolved above for both source and frozen builds.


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
