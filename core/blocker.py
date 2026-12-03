
from app.constants import INPUTS


def blocker_loop(
    client,
    target_tokens,
    stop_event,
    scan_codes_by_key,
    enabled_keys,
    errors,
    ui_queue
):
    """Block enabled mapped keys and publish currently held blocked keys."""

    held_blocked = set()

    input_order = {
        key: index
        for index, key in enumerate(INPUTS)
    }

    key_by_scan_code = {}

    for key in enabled_keys:
        code = scan_codes_by_key.get(key)

        if code is None:
            continue

        try:
            key_by_scan_code[int(code)] = key
        except (TypeError, ValueError):
            continue

    try:
        while not stop_event.is_set():

            batch = client.receive(timeout=100)

            for event in batch:

                if event.kind != "keyboard":
                    continue

                if event.token not in target_tokens:
                    continue

                state = event.state
                code = state.get("scan_code")

                try:
                    code = int(code)
                except (TypeError, ValueError):
                    continue

                flags = int(state.get("flags", 0))
                is_release = bool(flags & 0x01)

                matched = key_by_scan_code.get(code)

                if matched is None:
                    continue

                event.blocked = True

                if is_release:
                    held_blocked.discard(matched)
                else:
                    held_blocked.add(matched)

            if batch:
                client.send(batch)

            ui_queue.put((
                "blocked_live",
                sorted(
                    held_blocked,
                    key=lambda key: input_order.get(key, len(input_order))
                )
            ))

    except Exception as exc:

        if not stop_event.is_set():
            errors.put(f"Interceptor error: {exc}")
            stop_event.set()

    finally:
        held_blocked.clear()

        ui_queue.put(("blocked_live", []))
