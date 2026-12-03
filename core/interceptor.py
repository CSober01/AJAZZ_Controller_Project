import time


def wait_for_matching_devices(
    client,
    vendor_id,
    product_id,
    timeout=12.0,
    interval=0.25,
    stop_event=None,
):
    """Wait for Interceptor to enumerate the requested keyboard after startup."""
    hardware_prefix = f"VID_{int(vendor_id):04X}&PID_{int(product_id):04X}"
    deadline = time.monotonic() + timeout
    last_error = None

    while time.monotonic() < deadline:
        if stop_event is not None and stop_event.is_set():
            return set()

        try:
            devices = client.devices()
            tokens = {
                item.token
                for item in devices
                if hardware_prefix in str(
                    getattr(item, "hardware_id", "")
                ).strip().upper()
            }
            if tokens:
                return tokens
        except Exception as exc:
            last_error = exc

        time.sleep(interval)

    if last_error is not None:
        raise RuntimeError(
            f"Interceptor did not become ready within {timeout:.0f} seconds: {last_error}"
        ) from last_error
    return set()
