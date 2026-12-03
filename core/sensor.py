
import statistics
import time


def normalize_hardware_id(value):
    return str(value).strip().upper()


def read_adc(report, config):
    if (
        len(report) < 64
        or report[0] != 0x01
        or report[4] != config["row"]
        or report[5] != 44
    ):
        return None

    offset = 6 + config["col"] * 2

    if offset + 1 >= len(report):
        return None

    return (report[offset] << 8) | report[offset + 1]


def read_matrix_report(report):
    """Decode the AJAZZ raw-row HID report."""

    if (
        len(report) < 64
        or report[0] != 0x01
        or report[5] != 44
    ):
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


def sample_matrix(hid_device, duration=0.30):
    """Collect median ADC values for each observed matrix cell."""

    samples = {}
    deadline = time.monotonic() + duration

    while time.monotonic() < deadline:
        reports = hid_device.read(64)

        if not reports:
            time.sleep(0.002)
            continue

        report = bytes(reports)

        for cell, value in read_matrix_report(report).items():
            samples.setdefault(cell, []).append(value)

    return {
        cell: int(statistics.median(values))
        for cell, values in samples.items()
        if values
    }


def detect_changed_cell(released, pressed):
    """Find the most likely AJAZZ sensor cell activated by a key press."""

    candidates = []

    for cell, base in released.items():
        down = pressed.get(cell)

        if down is None:
            continue

        delta = base - down

        if delta >= 80:
            candidates.append({
                "delta": delta,
                "cell": cell,
                "released": base,
                "pressed": down,
            })

    if not candidates:
        return None

    candidates.sort(key=lambda item: item["delta"], reverse=True)

    best = candidates[0]

    # Reject ambiguous detections when two cells have very similar changes.
    if len(candidates) > 1:
        second = candidates[1]

        if second["delta"] >= best["delta"] * 0.90:
            return None

    row, col = best["cell"]

    return {
        "row": row,
        "col": col,
        "released": best["released"],
        "pressed": best["pressed"],
        "deadzone": 0.04,
    }
