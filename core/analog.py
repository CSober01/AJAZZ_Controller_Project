
import math

from app.constants import BUTTON_OUTPUTS, BUTTON_THRESHOLD


def normalize_adc(adc, config):
    """Convert raw ADC into normalized analog travel (0.0 - 1.0)."""

    try:
        released = float(config["released"])
        pressed = float(config["pressed"])
        adc = float(adc)
    except (KeyError, TypeError, ValueError):
        return 0.0

    span = released - pressed

    if not math.isfinite(span) or span <= 0:
        return 0.0

    if not math.isfinite(adc):
        return 0.0

    value = (released - adc) / span

    return max(0.0, min(1.0, value))


def apply_deadzone(value, deadzone):
    """Apply normalized deadzone."""

    value = max(0.0, min(1.0, float(value)))
    deadzone = max(0.0, min(0.99, float(deadzone)))

    if value <= deadzone:
        return 0.0

    return (value - deadzone) / (1.0 - deadzone)


def apply_smooth_response(position, sensitivity):
    """
    1 = slowest / deepest press
    100 = fastest / shortest press
    """

    position = max(0.0, min(1.0, float(position)))
    sensitivity = max(1, min(100, int(sensitivity)))

    actuation = 0.50 - ((sensitivity - 1) / 99.0) * 0.45
    actuation = max(0.05, min(0.50, actuation))

    if position <= actuation:
        return 0.0

    x = (position - actuation) / (1.0 - actuation)
    x = max(0.0, min(1.0, x))

    return x * x * (3.0 - 2.0 * x)


def normalize_stick(x, y):
    """Normalize stick magnitude to a maximum of 1.0."""

    x = float(x)
    y = float(y)

    if not math.isfinite(x) or not math.isfinite(y):
        return 0.0, 0.0

    magnitude = math.hypot(x, y)

    if magnitude > 1.0:
        x /= magnitude
        y /= magnitude

    return x, y


def build_outputs(values, mapping):
    """Convert physical key values into Xbox controller outputs."""

    result = {
        "RT": 0.0,
        "LT": 0.0,

        "LS_X+": 0.0,
        "LS_X-": 0.0,
        "LS_Y+": 0.0,
        "LS_Y-": 0.0,

        "RS_X+": 0.0,
        "RS_X-": 0.0,
        "RS_Y+": 0.0,
        "RS_Y-": 0.0,

        "LB": False,
        "RB": False,
        "A": False,
        "B": False,
        "X": False,
        "Y": False,
    }

    for input_key, output_key in mapping.items():

        try:
            value = float(values.get(input_key, 0.0))
        except (TypeError, ValueError):
            value = 0.0

        if not math.isfinite(value):
            value = 0.0

        value = max(0.0, min(1.0, value))

        if output_key == "NONE":
            continue

        if output_key in ("RT", "LT"):
            result[output_key] = max(result[output_key], value)

        elif output_key in BUTTON_OUTPUTS:
            result[output_key] = (
                result[output_key]
                or value >= BUTTON_THRESHOLD
            )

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
        "BUTTONS": {
            key: result[key]
            for key in BUTTON_OUTPUTS
        },
    }
