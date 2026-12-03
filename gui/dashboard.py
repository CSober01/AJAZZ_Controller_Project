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
            background=self.colors["background"],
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
        self._page_heading(tab, "Dashboard", "Live device status and virtual controller output.")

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

        self.profile_label = ttk.Label(profile_card, textvariable=self.profile_label_var, style="Card.TLabel")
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


        status_card = ttk.LabelFrame(tab, text="Device Status", style="Card.TLabelframe")
        status_card.pack(fill="x", pady=12)

        status_grid = ttk.Frame(status_card, style="Card.TFrame")
        status_grid.pack(fill="x")
        self._status_row(status_grid, 0, "Sensor HID (MI_02)", self.sensor_var)
        self._status_row(status_grid, 1, "Keyboard Interceptor (MI_01)", self.interceptor_var)
        self._status_row(status_grid, 2, "Virtual Controller", self.virtual_controller_status_var)
        self._status_row(status_grid, 3, "Currently blocked", self.blocked_var)
        status_grid.grid_columnconfigure(1, minsize=280, weight=1)
        self.blocked_status_label = status_grid.grid_slaves(row=3, column=1)[0]
        self.blocked_status_label.configure(width=42, anchor="w")

        stick_status = ttk.Frame(status_card, style="Card.TFrame")
        stick_status.pack(fill="x", pady=(8, 2))
        self.left_stick_status_var = tk.StringVar(value="Left Stick: OFF")
        self.right_stick_status_var = tk.StringVar(value="Right Stick: OFF")
        self.left_stick_status_label = ttk.Label(
            stick_status, textvariable=self.left_stick_status_var, width=24, style="Card.TLabel"
        )
        self.left_stick_status_label.pack(side="left", padx=(0, 14))
        self.right_stick_status_label = ttk.Label(
            stick_status, textvariable=self.right_stick_status_var, width=24, style="Card.TLabel"
        )
        self.right_stick_status_label.pack(side="left")

        scan_card = ttk.LabelFrame(status_card, text="Scan Progress", style="Card.TLabelframe", padding=8)
        scan_card.pack(fill="x", pady=(8, 0))
        self.scan_progress_card = scan_card
        self.scan_instruction_var = tk.StringVar(value="Run Scan Keys + Analog to begin.")
        ttk.Label(
            scan_card,
            textvariable=self.scan_instruction_var,
            font=("Segoe UI", 9, "bold"),
            anchor="w",
            style="CardSection.TLabel",
        ).pack(fill="x", pady=(0, 7))

        self.scan_step_labels = {}
        self.scan_step_states = {}
        scan_steps = ttk.Frame(scan_card, style="Card.TFrame")
        scan_steps.pack(fill="x")
        for index, key in enumerate(("W", "S", "A", "D", "UP", "DOWN", "LEFT", "RIGHT")):
            tile = tk.Label(
                scan_steps,
                text=f"{self._display_key(key)}\nWAITING",
                width=9,
                height=2,
                font=("Segoe UI", 9, "bold"),
                bg="#202E3A",
                fg="#8EA2B3",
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

        visual_card = ttk.LabelFrame(tab, text="Live Input Visualizer", style="Card.TLabelframe")
        self.visual_card = visual_card
        visual_card.pack(fill="both", expand=True)

        self.controller_canvas = tk.Canvas(
            visual_card,
            height=520,
            width=1,
            background="#0B0F14",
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
        if self.active_page == "Dashboard":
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
            "OFF": ("#202832", "#718392"),
            "WAITING": ("#202E3A", "#A8BAC7"),
            "PRESS NOW": ("#4B3D1A", "#F8D775"),
            "HOLD": ("#123C49", "#31D7F5"),
            "RELEASE KEY": ("#4B3D1A", "#F8D775"),
            "DONE": ("#153C36", "#48D6B0"),
            "SAVED": ("#263544", "#C4D2DC"),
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

        if " · RELEASE KEY" in message:
            requested = message.split(" · RELEASE KEY", 1)[0].strip()
            key = self._key_from_display(requested)
            if key:
                self._set_scan_step(key, "RELEASE KEY")
            self.scan_instruction_var.set(
                f"Release {requested} to complete this scan step."
            )
            return

        if " · DONE" in message:
            requested = message.split(" · DONE", 1)[0].strip()
            key = self._key_from_display(requested)
            if key:
                self._set_scan_step(key, "DONE")
            self.scan_instruction_var.set(
                f"{requested} released. Scan step completed."
            )
            return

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

        if "released before scan was ready" in message.lower():
            requested = message.split(" released before", 1)[0].strip()
            key = self._key_from_display(requested)
            if key:
                self._set_scan_step(key, "PRESS NOW")
            self.scan_instruction_var.set(
                f"{requested} was released before its analog position was captured. "
                "Press and hold until RELEASE KEY appears."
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
                self._set_scan_step(key, "SAVED")
            self.scan_instruction_var.set("All requested keys scanned and saved.")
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
        """Render the mapped gamepad output as a compact live input dashboard."""
        self._controller_redraw_pending = False
        canvas = getattr(self, "controller_canvas", None)
        if canvas is None or not canvas.winfo_exists():
            return

        canvas.delete("all")
        width = max(canvas.winfo_width(), 1)
        height = max(canvas.winfo_height(), 1)
        scale = min(width / 1000.0, height / 520.0)
        offset_x = (width - 1000.0 * scale) / 2.0
        offset_y = (height - 520.0 * scale) / 2.0

        def p(x, y):
            return offset_x + x * scale, offset_y + y * scale

        def font(size, bold=False):
            return ("Segoe UI", max(7, int(size * scale)), "bold" if bold else "normal")

        def text(x, y, value, color="#DCE7F5", size=10, bold=False, anchor="center"):
            px, py = p(x, y)
            canvas.create_text(
                px, py, text=value, fill=color, font=font(size, bold), anchor=anchor
            )

        def rect(x1, y1, x2, y2, fill, outline="", line=1):
            ax, ay = p(x1, y1)
            bx, by = p(x2, y2)
            canvas.create_rectangle(
                ax, ay, bx, by, fill=fill, outline=outline, width=max(1, line * scale)
            )

        def line(x1, y1, x2, y2, color="#334155", thickness=1, dash=None):
            ax, ay = p(x1, y1)
            bx, by = p(x2, y2)
            canvas.create_line(
                ax, ay, bx, by, fill=color,
                width=max(1, thickness * scale), dash=dash
            )

        def circle(cx, cy, radius, fill="", outline="#475569", thickness=1):
            x, y = p(cx, cy)
            r = radius * scale
            canvas.create_oval(
                x-r, y-r, x+r, y+r, fill=fill, outline=outline,
                width=max(1, thickness * scale)
            )

        def panel(x1, y1, x2, y2, title, subtitle=None):
            rect(x1, y1, x2, y2, "#111C2D", "#26364B", 1)
            text(x1 + 18, y1 + 18, title, "#E6EDF7", 11, True, "w")
            if subtitle:
                text(x1 + 18, y1 + 38, subtitle, "#8293AA", 8, False, "w")

        mapping = self._active_profile_mapping()
        output_values = {}
        for key, output in mapping.items():
            output_values[output] = max(
                output_values.get(output, 0.0), self._read_input(key)
            )

        # Header status
        text(34, 25, "VIRTUAL XINPUT OUTPUT", "#8FA4BE", 9, True, "w")
        text(966, 25, self.selected_profile.get().upper(), "#31D7F5", 9, True, "e")

        # Left and right stick telemetry
        stick_specs = (
            ("LEFT STICK", "LX", "LY", 32, 330, self.left_stick_status_var.get().endswith("ON")),
            ("RIGHT STICK", "RX", "RY", 352, 650, self.right_stick_status_var.get().endswith("ON")),
        )
        for title, axis_x, axis_y, x1, x2, enabled in stick_specs:
            panel(x1, 58, x2, 330, title, "POSITION / NORMALIZED AXES")
            cx = (x1 + x2) / 2
            cy = 207
            radius = 82
            state_color = "#31D7F5" if enabled else "#718392"
            text(x2 - 18, 77, "ACTIVE" if enabled else "DISABLED",
                 state_color, 8, True, "e")

            # Grid and crosshair
            circle(cx, cy, radius, "#0B1422", "#53657D", 2)
            circle(cx, cy, radius * 0.66, "", "#26384E", 1)
            circle(cx, cy, radius * 0.33, "", "#26384E", 1)
            line(cx - radius, cy, cx + radius, cy, "#3A4A60", 1)
            line(cx, cy - radius, cx, cy + radius, "#3A4A60", 1)

            raw_x = self._read_axis(axis_x) if enabled else 0.0
            raw_y = self._read_axis(axis_y) if enabled else 0.0
            knob_x = cx + max(-1.0, min(1.0, raw_x)) * radius
            knob_y = cy - max(-1.0, min(1.0, raw_y)) * radius

            # Direction labels make the axis orientation explicit.
            text(cx, cy - radius - 13, "UP", "#71839A", 7, True)
            text(cx, cy + radius + 13, "DOWN", "#71839A", 7, True)
            text(cx - radius - 16, cy, "L", "#71839A", 7, True)
            text(cx + radius + 16, cy, "R", "#71839A", 7, True)

            circle(knob_x, knob_y, 12, "#31D7F5" if enabled else "#263544",
                   "#C5F7FF" if enabled else "#718392", 2)
            text(cx, 315, f"X {raw_x:+.2f}     Y {raw_y:+.2f}",
                 "#C9D7E8" if enabled else "#718392", 9, True)

        # Button outputs remain separate from the compact trigger meters below.
        panel(672, 58, 968, 330, "BUTTON OUTPUTS", "LIVE MAPPED BUTTONS")

        button_names = ("LB", "RB", "A", "B", "X", "Y")
        button_positions = (
            (720, 150), (820, 150), (920, 150),
            (720, 224), (820, 224), (920, 224),
        )
        for name, (cx, cy) in zip(button_names, button_positions):
            mapped = name in mapping.values()
            active = output_values.get(name, 0.0) >= 0.5
            fill = "#123C49" if active else "#263544" if mapped else "#17212B"
            outline = "#31D7F5" if active else "#52687A" if mapped else "#344553"
            circle(cx, cy, 15, fill, outline, 1)
            text(cx, cy, name, "#C5F7FF" if active else "#C9D7E8" if mapped else "#718392",
                 8, True)
            text(cx, cy + 25, "ON" if active else "READY" if mapped else "OFF",
                 "#31D7F5" if active else "#8FA4BE" if mapped else "#718392", 7, True)

        # Physical keyboard analog travel, shown separately from mapped output.
        text(34, 365, "INPUT LEVEL", "#8FA4BE", 9, True, "w")
        text(966, 365, "0–100% ANALOG TRAVEL", "#8299AC", 8, False, "e")

        # Keep each key group in a compact vertical list so WASD and arrows
        # remain easy to compare at the same time.
        key_groups = (
            ("WASD", ("W", "A", "S", "D"), 32),
            ("ARROW KEYS", ("UP", "LEFT", "DOWN", "RIGHT"), 438),
        )
        key_labels = {
            "UP": "↑", "DOWN": "↓", "LEFT": "←", "RIGHT": "→",
        }
        for group_title, keys, x1 in key_groups:
            text(x1, 385, group_title, "#AFC1D7", 8, True, "w")
            for row, key in enumerate(keys):
                y1 = 399 + row * 27
                value = self._read_input(key)
                active = value > 0.01
                label = key_labels.get(key, key)
                text(x1, y1 + 7, label, "#E2EAF4" if active else "#91A1B5",
                     8, True, "w")
                rect(x1 + 34, y1 + 2, x1 + 330, y1 + 11,
                     "#1D2A3B", "#2B3C52", 1)
                if value > 0:
                    rect(x1 + 35, y1 + 3,
                         x1 + 35 + 294 * max(0.0, min(1.0, value)), y1 + 10,
                         "#31D7F5" if active else "#718392", "", 0)
                text(x1 + 350, y1 + 7, f"{value * 100:3.0f}%",
                     "#91F0FF" if active else "#718392", 8, True, "e")

        # Triggers keep their own compact meter pair beside the key columns.
        trigger_x = 844
        text(trigger_x, 385, "TRIGGERS", "#AFC1D7", 8, True, "w")
        for index, trigger in enumerate(("LT", "RT")):
            y1 = 405 + index * 35
            mapped = trigger in mapping.values()
            value = self._read_axis(trigger) if mapped else 0.0
            text(trigger_x, y1 + 7, trigger,
                 "#DCE7F5" if mapped else "#718392", 8, True, "w")
            rect(trigger_x + 27, y1 + 2, trigger_x + 104, y1 + 11,
                 "#1D2A3B", "#2B3C52", 1)
            if mapped and value > 0:
                rect(trigger_x + 28, y1 + 3,
                     trigger_x + 28 + 75 * max(0.0, min(1.0, value)),
                     y1 + 10, "#31D7F5", "", 0)
            text(966, y1 + 7, f"{value * 100:3.0f}%" if mapped else "OFF",
                 "#A9C4DE" if mapped else "#718392", 7, True, "e")

        text(500, 510, "Stick dots show virtual axis position • Key bars show analog switch travel",
             "#71839A", 8, False)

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

