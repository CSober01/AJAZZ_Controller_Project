import time


def create_initialized_client(client_factory, attempts=2, retry_delay=0.75):
    """Create and initialize a fresh Interceptor client, retrying transient startup errors."""
    last_error = None
    for attempt in range(max(1, int(attempts))):
        client = client_factory()
        try:
            client.initialize()
            return client
        except Exception as exc:
            last_error = exc
            try:
                client.close()
            except Exception:
                pass
            if attempt + 1 < attempts:
                time.sleep(retry_delay)

    raise RuntimeError(
        f"Could not initialize Interceptor after {attempts} attempts: {last_error}"
    ) from last_error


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
