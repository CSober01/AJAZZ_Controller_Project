import tkinter as tk
from tkinter import ttk


class DashboardMixin(object):
    def _build_dashboard(self):
        # Keep the Dashboard usable on short or narrow windows.
        self.dashboard_container = ttk.Frame(self.dashboard_tab)
        self.dashboard_container.pack(fill="both", expand=True)

        self.dashboard_scroll_canvas = tk.Canvas(
            self.dashboard_container,
            highlightthickness=0,
            borderwidth=0,
        )
        self.dashboard_scrollbar = ttk.Scrollbar(
            self.dashboard_container,
            orient="vertical",
            command=self.dashboard_scroll_canvas.yview,
        )
        self.dashboard_scroll_canvas.configure(
            yscrollcommand=self.dashboard_scrollbar.set
        )
        self.dashboard_scrollbar.pack(side="right", fill="y")
        self.dashboard_scroll_canvas.pack(side="left", fill="both", expand=True)

        self.dashboard_content = ttk.Frame(self.dashboard_scroll_canvas)
        self.dashboard_canvas_window = self.dashboard_scroll_canvas.create_window(
            (0, 0), window=self.dashboard_content, anchor="nw"
        )
        self.dashboard_content.bind(
            "<Configure>",
            lambda event: self.dashboard_scroll_canvas.configure(
                scrollregion=self.dashboard_scroll_canvas.bbox("all")
            ),
        )
        self.dashboard_scroll_canvas.bind(
            "<Configure>",
            lambda event: self.dashboard_scroll_canvas.itemconfigure(
                self.dashboard_canvas_window, width=event.width
            ),
        )
        self.dashboard_scroll_canvas.bind(
            "<Enter>", self._bind_dashboard_mousewheel
        )
        self.dashboard_scroll_canvas.bind(
            "<Leave>", self._unbind_dashboard_mousewheel
        )

        tab = self.dashboard_content

        top = ttk.Frame(tab)
        top.pack(fill="x")

        profile_card = ttk.LabelFrame(top, text="Active Profile", style="Card.TLabelframe")
        profile_card.pack(side="left", fill="both", expand=True, padx=(0, 8))

        self.dashboard_profile = ttk.Combobox(
            profile_card,
            textvariable=self.selected_profile,
            state="readonly",
            width=22,
        )
        self.dashboard_profile.pack(anchor="w", pady=(4, 8))
        self.dashboard_profile.bind("<<ComboboxSelected>>", self._on_profile_selected)

        self.profile_label = ttk.Label(profile_card, textvariable=self.profile_label_var)
        self.profile_label.pack(anchor="w")

        action_card = ttk.LabelFrame(top, text="Controller", style="Card.TLabelframe")
        action_card.pack(side="left", fill="both", expand=True, padx=(8, 0))

        self.start_button = ttk.Button(
            action_card,
            text="Scan Keys + Analog",
            style="Primary.TButton",
            command=self._start_scan,
        )
        self.start_button.pack(fill="x", pady=(3, 6))
        self._update_primary_action()

        self.stop_button = ttk.Button(
            action_card,
            text="Stop Controller",
            command=self.stop_controller,
            state="disabled",
        )
        self.stop_button.pack(fill="x")

        status_card = ttk.LabelFrame(tab, text="Device Status", style="Card.TLabelframe")
        status_card.pack(fill="x", pady=12)

        status_grid = ttk.Frame(status_card)
        status_grid.pack(fill="x")
        self._status_row(status_grid, 0, "Sensor HID (MI_02)", self.sensor_var)
        self._status_row(status_grid, 1, "Keyboard Interceptor (MI_01)", self.interceptor_var)
        self._status_row(status_grid, 2, "Currently blocked", self.blocked_var)
        status_grid.grid_columnconfigure(1, minsize=280, weight=1)
        self.blocked_status_label = status_grid.grid_slaves(row=2, column=1)[0]
        self.blocked_status_label.configure(width=42, anchor="w")

        stick_status = ttk.Frame(status_card)
        stick_status.pack(fill="x", pady=(8, 2))
        self.left_stick_status_var = tk.StringVar(value="Left Stick: OFF")
        self.right_stick_status_var = tk.StringVar(value="Right Stick: OFF")
        self.left_stick_status_label = ttk.Label(
            stick_status, textvariable=self.left_stick_status_var, width=24
        )
        self.left_stick_status_label.pack(side="left", padx=(0, 14))
        self.right_stick_status_label = ttk.Label(
            stick_status, textvariable=self.right_stick_status_var, width=24
        )
        self.right_stick_status_label.pack(side="left")

        scan_card = ttk.LabelFrame(status_card, text="Scan Progress", padding=8)
        scan_card.pack(fill="x", pady=(8, 0))
        self.scan_progress_card = scan_card
        self.scan_instruction_var = tk.StringVar(value="Run Scan Keys + Analog to begin.")
        ttk.Label(
            scan_card,
            textvariable=self.scan_instruction_var,
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        ).pack(fill="x", pady=(0, 7))

        self.scan_step_labels = {}
        self.scan_step_states = {}
        scan_steps = ttk.Frame(scan_card)
        scan_steps.pack(fill="x")
        for index, key in enumerate(("W", "S", "A", "D", "UP", "DOWN", "LEFT", "RIGHT")):
            tile = tk.Label(
                scan_steps,
                text=f"{self._display_key(key)}\nWAITING",
                width=9,
                height=2,
                font=("Segoe UI", 9, "bold"),
                bg="#3B475A",
                fg="#CBD5E1",
                relief="flat",
                bd=0,
            )
            tile.grid(row=0, column=index, sticky="ew", padx=2)
            scan_steps.grid_columnconfigure(index, weight=1, uniform="scan")
            self.scan_step_labels[key] = tile
            self.scan_step_states[key] = "WAITING"

        self._initialize_scan_progress()
        self.scan_status_var.trace_add("write", self._on_scan_status_changed)
        self._hide_scan_progress()

        visual_card = ttk.LabelFrame(tab, text="Virtual Xbox Controller", style="Card.TLabelframe")
        self.visual_card = visual_card
        visual_card.pack(fill="both", expand=True)

        self.controller_canvas = tk.Canvas(
            visual_card,
            height=280,
            width=1,
            background="#111827",
            highlightthickness=0,
            bd=0,
        )
        self.controller_canvas.pack(fill="both", expand=True)
        self.controller_canvas.bind(
            "<Configure>",
            lambda event: self._schedule_controller_redraw(),
        )

        # Coalesce rapid axis/input variable updates into one canvas redraw.
        self._controller_redraw_pending = False
        for variable in self.axis_vars.values():
            variable.trace_add("write", self._schedule_controller_redraw)
        for variable in self.live_vars.values():
            variable.trace_add("write", self._schedule_controller_redraw)
        for variable in (
            self.wasd_enabled_var,
            self.arrows_enabled_var,
            self.selected_profile,
        ):
            variable.trace_add("write", self._on_controller_configuration_changed)

        self._refresh_stick_status()
        self._schedule_controller_redraw()

    def _show_scan_progress(self):
        if not self.scan_progress_card.winfo_manager():
            self.scan_progress_card.pack(fill="x", pady=(8, 0))
        self._initialize_scan_progress()
        self._schedule_controller_redraw()

    def _hide_scan_progress(self):
        if self.scan_progress_card.winfo_manager():
            self.scan_progress_card.pack_forget()

    def _bind_dashboard_mousewheel(self, event=None):
        self.root.bind_all("<MouseWheel>", self._on_dashboard_mousewheel)

    def _unbind_dashboard_mousewheel(self, event=None):
        self.root.unbind_all("<MouseWheel>")

    def _on_dashboard_mousewheel(self, event):
        if self.notebook.select() == str(self.dashboard_tab):
            self.dashboard_scroll_canvas.yview_scroll(
                int(-event.delta / 120), "units"
            )

    @staticmethod
    def _display_key(key):
        return {"UP": "↑", "DOWN": "↓", "LEFT": "←", "RIGHT": "→"}.get(key, key)

    def _status_row(self, parent, row, label, variable):
        ttk.Label(parent, text=label, width=30).grid(
            row=row, column=0, sticky="w", pady=3
        )
        ttk.Label(parent, textvariable=variable).grid(
            row=row, column=1, sticky="w", pady=3
        )

    def _initialize_scan_progress(self):
        enabled = set(self._enabled_inputs())
        sensors = self.config_data.get("key_sensors", {})
        scan_saved = self.config_data.get("scan_completed") is True
        for key in self.scan_step_labels:
            if key not in enabled:
                state = "OFF"
            elif scan_saved and key in sensors:
                state = "SAVED"
            else:
                state = "WAITING"
            self._set_scan_step(key, state)

    def _set_scan_step(self, key, state):
        if key not in self.scan_step_labels:
            return
        self.scan_step_states[key] = state
        palette = {
            "OFF": ("#303B4D", "#9CA3AF"),
            "WAITING": ("#3B475A", "#CBD5E1"),
            "PRESS NOW": ("#A16207", "#FFFBEB"),
            "HOLD": ("#1D4ED8", "#EFF6FF"),
            "DONE": ("#166534", "#F0FDF4"),
            "SAVED": ("#334155", "#E2E8F0"),
        }
        background, foreground = palette.get(state, palette["WAITING"])
        self.scan_step_labels[key].configure(
            text=f"{self._display_key(key)}\n{state}",
            bg=background,
            fg=foreground,
        )

    def _on_scan_status_changed(self, *_):
        message = self.scan_status_var.get().strip()
        if not message:
            return

        if message == "Initializing scanner...":
            self._show_scan_progress()
            self.scan_instruction_var.set(
                "Preparing keyboard and analog sensor. Keep all keys released."
            )
            for key in self.scan_inputs:
                self._set_scan_step(key, "WAITING")
            return

        # Existing scanner messages contain the current index and requested key.
        if "Release all keys, then press and hold " in message:
            try:
                prefix, requested = message.split("Release all keys, then press and hold ", 1)
                index = int(prefix.split("/", 1)[0].split()[-1])
                key = self._key_from_display(requested.strip())
                self.scan_instruction_var.set(
                    f"Step {index}/{len(self.scan_inputs)} — Release all keys, then press and hold {requested.strip()}."
                )
                for position, scan_key in enumerate(self.scan_inputs, start=1):
                    if position < index:
                        self._set_scan_step(scan_key, "DONE")
                    elif position == index:
                        self._set_scan_step(scan_key, "PRESS NOW")
                    else:
                        self._set_scan_step(scan_key, "WAITING")
                if key:
                    self._set_scan_step(key, "PRESS NOW")
                return
            except (ValueError, IndexError):
                pass

        if "detected · keep holding" in message.lower():
            requested = message.split(" detected", 1)[0].strip()
            key = self._key_from_display(requested)
            if key:
                self._set_scan_step(key, "HOLD")
            self.scan_instruction_var.set(
                f"{requested} detected. Keep holding until the scanner confirms the key."
            )
            return

        if message.startswith("Detected ") and " · scan " in message:
            requested = message[len("Detected "):].split(" · scan ", 1)[0].strip()
            key = self._key_from_display(requested)
            if key:
                self._set_scan_step(key, "DONE")
            self.scan_instruction_var.set(
                f"{requested} scanned successfully. Preparing the next key..."
            )
            return

        if "press too short" in message.lower():
            requested = message.split(" press too short", 1)[0].strip()
            key = self._key_from_display(requested)
            if key:
                self._set_scan_step(key, "PRESS NOW")
            self.scan_instruction_var.set(
                f"{requested} was released too quickly. Press and hold it again."
            )
            return

        if message.startswith("Scan complete"):
            for key in self.scan_inputs:
                self._set_scan_step(key, "DONE")
            self.scan_instruction_var.set("All requested keys scanned. Scan data saved.")
            return

        if message == "Scan cancelled":
            self.scan_instruction_var.set("Scan cancelled. Completed keys are retained; retry to finish.")
            return

        if message == "Scan failed":
            self.scan_instruction_var.set("Scan failed. Check the device connection and retry.")
            return

        if message.startswith("Timed out"):
            self.scan_instruction_var.set(message)
            return

        self.scan_instruction_var.set(message)

    @staticmethod
    def _key_from_display(value):
        return {
            "↑": "UP",
            "↓": "DOWN",
            "←": "LEFT",
            "→": "RIGHT",
        }.get(value, value if value in ("W", "S", "A", "D") else None)

    def _on_controller_configuration_changed(self, *_):
        self._initialize_scan_progress()
        self._refresh_stick_status()
        self._schedule_controller_redraw()

    def _refresh_stick_status(self):
        enabled = set(self._enabled_inputs())
        profile = self.config_data.get("profiles", {}).get(
            self.selected_profile.get(), {}
        )
        left_on = any(
            key in enabled and str(output).startswith("LS_")
            for key, output in profile.items()
        )
        right_on = any(
            key in enabled and str(output).startswith("RS_")
            for key, output in profile.items()
        )
        self.left_stick_status_var.set(
            f"Left Stick: {'ON' if left_on else 'OFF'}"
        )
        self.right_stick_status_var.set(
            f"Right Stick: {'ON' if right_on else 'OFF'}"
        )

    def _schedule_controller_redraw(self, *_):
        if not hasattr(self, "controller_canvas"):
            return
        if self._controller_redraw_pending:
            return
        self._controller_redraw_pending = True
        self.root.after_idle(self._redraw_controller)

    def _read_axis(self, key):
        try:
            return max(-1.0, min(1.0, float(self.axis_vars[key].get())))
        except (KeyError, TypeError, ValueError):
            return 0.0

    def _read_input(self, key):
        try:
            return max(
                0.0,
                min(1.0, float(self.live_vars[key].get().replace("%", "")) / 100.0),
            )
        except (KeyError, TypeError, ValueError):
            return 0.0

    def _active_profile_mapping(self):
        profile = self.config_data.get("profiles", {}).get(
            self.selected_profile.get(), {}
        )
        enabled = set(self._enabled_inputs())
        return {
            key: output
            for key, output in profile.items()
            if key in enabled and output and output != "NONE"
        }

    def _redraw_controller(self):
        self._controller_redraw_pending = False
        canvas = getattr(self, "controller_canvas", None)
        if canvas is None or not canvas.winfo_exists():
            return

        canvas.delete("all")
        width = max(canvas.winfo_width(), 1)
        height = max(canvas.winfo_height(), 1)
        scale = min(width / 900.0, height / 320.0)
        offset_x = (width - 900.0 * scale) / 2.0
        offset_y = (height - 320.0 * scale) / 2.0
        scale_x = scale
        scale_y = scale

        def point(x, y):
            return offset_x + x * scale_x, offset_y + y * scale_y

        def oval(cx, cy, radius, fill, outline="#64748B", line=2):
            x, y = point(cx, cy)
            rx = radius * scale_x
            ry = radius * scale_y
            return canvas.create_oval(
                x - rx, y - ry, x + rx, y + ry,
                fill=fill, outline=outline, width=line,
            )

        def label(x, y, text, color="#E5E7EB", size=10, bold=True):
            px, py = point(x, y)
            canvas.create_text(
                px, py, text=text, fill=color,
                font=("Segoe UI", size, "bold" if bold else "normal"),
            )

        mapping = self._active_profile_mapping()
        used_outputs = set(mapping.values())
        active_outputs = set()
        for key, output in mapping.items():
            if self._read_input(key) >= 0.5:
                active_outputs.add(output)

        # Controller shell.
        shell = [
            150, 92, 250, 64, 650, 64, 750, 92,
            830, 150, 870, 250, 820, 285, 750, 218,
            150, 218, 80, 285, 30, 250, 70, 150,
        ]
        coords = []
        for index in range(0, len(shell), 2):
            coords.extend(point(shell[index], shell[index + 1]))
        canvas.create_polygon(
            *coords,
            smooth=True,
            splinesteps=24,
            fill="#263449",
            outline="#64748B",
            width=3,
        )

        # Shoulder controls and triggers.
        for name, output, cx in (("LB", "LB", 270), ("RB", "RB", 630)):
            is_used = output in used_outputs
            is_active = output in active_outputs
            fill = "#22C55E" if is_active else "#475569" if is_used else "#1F2937"
            oval(cx, 102, 22, fill)
            label(cx, 102, name, "#FFFFFF" if is_used else "#9CA3AF", 9)
            label(cx, 76, "READY" if is_used else "OFF",
                  "#86EFAC" if is_used else "#9CA3AF", 8)

        for name, output, cx in (("LT", "LT", 390), ("RT", "RT", 510)):
            is_used = output in used_outputs
            value = self._read_axis(name) if is_used else 0.0
            label(cx, 91, f"{name} {'ON' if is_used else 'OFF'}", "#E5E7EB", 9)
            x1, y1 = point(cx - 38, 112)
            x2, y2 = point(cx + 38, 122)
            canvas.create_rectangle(x1, y1, x2, y2, fill="#111827", outline="#64748B")
            if is_used and value > 0:
                fill_x = x1 + (x2 - x1) * value
                canvas.create_rectangle(x1, y1, fill_x, y2, fill="#22C55E", outline="")
            label(cx, 137, f"{value * 100:3.0f}%" if is_used else "OFF",
                  "#86EFAC" if is_used else "#9CA3AF", 8)

        # Left and right analog sticks.
        for title, axis_x, axis_y, cx, output_prefix, enabled in (
            ("LEFT STICK", "LX", "LY", 335, "LS_", self.left_stick_status_var.get().endswith("ON")),
            ("RIGHT STICK", "RX", "RY", 565, "RS_", self.right_stick_status_var.get().endswith("ON")),
        ):
            cy = 205
            state = "ON" if enabled else "OFF"
            color = "#22C55E" if enabled else "#64748B"
            label(cx, 151, f"{title} · {state}", color, 9)
            oval(cx, cy, 49, "#111827", outline="#94A3B8", line=2)
            oval(cx, cy, 31, "#1F2937", outline="#475569", line=1)
            dx = self._read_axis(axis_x) * 27 if enabled else 0.0
            dy = -self._read_axis(axis_y) * 27 if enabled else 0.0
            oval(cx + dx, cy + dy, 14, "#22C55E" if enabled else "#64748B",
                 outline="#D1D5DB", line=1)
            label(cx, 267, f"X {self._read_axis(axis_x):+.2f}  Y {self._read_axis(axis_y):+.2f}"
                  if enabled else "OFF", "#E5E7EB" if enabled else "#9CA3AF", 8, False)

        # D-pad is shown as OFF because this build does not map D-pad outputs.
        dpad_x, dpad_y = point(150, 190)
        dpad_w = 18 * scale_x
        dpad_h = 18 * scale_y
        canvas.create_rectangle(
            dpad_x - dpad_w / 2, dpad_y - dpad_h * 1.5,
            dpad_x + dpad_w / 2, dpad_y + dpad_h * 1.5,
            fill="#475569", outline="#94A3B8",
        )
        canvas.create_rectangle(
            dpad_x - dpad_w * 1.5, dpad_y - dpad_h / 2,
            dpad_x + dpad_w * 1.5, dpad_y + dpad_h / 2,
            fill="#475569", outline="#94A3B8",
        )
        label(150, 247, "D-PAD · OFF", "#9CA3AF", 8)

        # ABXY face buttons. Unmapped controls explicitly remain OFF.
        face_buttons = (
            ("Y", 750, 158),
            ("X", 710, 198),
            ("B", 790, 198),
            ("A", 750, 238),
        )
        for name, cx, cy in face_buttons:
            is_used = name in used_outputs
            is_active = name in active_outputs
            fill = "#22C55E" if is_active else "#475569" if is_used else "#1F2937"
            oval(cx, cy, 17, fill, outline="#94A3B8", line=1)
            label(cx, cy, name, "#FFFFFF" if is_used else "#9CA3AF", 10)
            label(cx, cy + 27, "READY" if is_used else "OFF",
                  "#86EFAC" if is_used else "#9CA3AF", 7)

        label(450, 295, "Mapped controls show READY · active inputs highlight green · unused controls show OFF",
              "#94A3B8", 8, False)

    def _live_row(self, parent, key):
        row = ttk.Frame(parent, padding=(8, 4))
        row.pack(fill="x")
        label = (
            "DN" if key == "DOWN"
            else "LT" if key == "LEFT"
            else "RT" if key == "RIGHT"
            else key
        )
        ttk.Label(row, text=label, style="Key.TLabel", width=7).pack(side="left")
        bar = ttk.Progressbar(row, maximum=100, length=130)
        bar.pack(side="left", fill="x", expand=True, padx=6)
        value_label = ttk.Label(
            row,
            textvariable=self.live_vars[key],
            width=7,
            anchor="e",
            font=("Consolas", 9),
        )
        value_label.pack(side="right")
        setattr(self, f"bar_{key}", bar)
