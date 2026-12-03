import math
import queue
import statistics
import threading
import time
import tkinter as tk
from tkinter import ttk
import hid
import vgamepad as vg
from interceptor_keyboard_mouse import Client

from app.constants import (APP_TITLE, CONFIG_PATH, VID, PID, RAW_ROWS_ON, RAW_ROWS_OFF,
    EMA_ALPHA, UPDATE_INTERVAL, BUTTON_THRESHOLD, INPUTS, KEY_CONFIG, OUTPUT_CHOICES,
    BUTTON_OUTPUTS, DEFAULT_CONFIG)
from config.config_manager import save_config, load_config
from core.analog import normalize_adc, apply_deadzone, apply_smooth_response, normalize_stick, build_outputs
from core.sensor import normalize_hardware_id, read_adc, read_matrix_report, sample_matrix, detect_changed_cell
from core.blocker import blocker_loop

class ProfilesMixin(object):
    def _build_profiles_tab(self):
        tab = self.profiles_tab

        self._page_heading(tab, "Profiles", "Keep separate key mappings for different games and control schemes.")

        self.profile_list = tk.Listbox(tab, height=12, exportselection=False,
            bg=self.colors["surface"], fg=self.colors["text"],
            selectbackground=self.colors["cyan_dark"], selectforeground=self.colors["cyan"],
            highlightthickness=1, highlightbackground=self.colors["border"],
            relief="flat", font=("Segoe UI", 10))
        self.profile_list.pack(fill="both", expand=True)

        buttons = ttk.Frame(tab)
        buttons.pack(fill="x", pady=12)
        for column in range(3):
            buttons.grid_columnconfigure(column, weight=1, uniform="profile-actions")
        ttk.Button(buttons, text="Create Profile", command=self._create_profile).grid(row=0, column=0, sticky="ew", padx=(0, 5))
        ttk.Button(buttons, text="Delete Selected", command=self._delete_profile).grid(row=0, column=1, sticky="ew", padx=5)
        ttk.Button(buttons, text="Set Active", style="Primary.TButton", command=self._activate_list_profile).grid(row=0, column=2, sticky="ew", padx=(5, 0))


    def _refresh_profile_list(self):
        names = list(self.config_data["profiles"].keys())
        self.dashboard_profile["values"] = names
        self.mapping_profile["values"] = names
        if self.selected_profile.get() not in names:
            self.selected_profile.set(names[0])
        self.mapping_profile.set(self.selected_profile.get())
        self.profile_label_var.set(self.selected_profile.get())

        self.profile_list.delete(0, tk.END)
        for name in names:
            suffix = "  (active)" if name == self.selected_profile.get() else ""
            self.profile_list.insert(tk.END, name + suffix)


    def _on_profile_selected(self, _event=None):
        name = self.selected_profile.get()
        if name not in self.config_data["profiles"]:
            return
        self.config_data["active_profile"] = name
        self.profile_label_var.set(name)
        self.mapping_profile.set(name)
        self._load_mapping_editor()
        self._persist_config()


    def _on_mapping_profile_selected(self, _event=None):
        name = self.mapping_profile.get()
        if name in self.config_data["profiles"]:
            self.selected_profile.set(name)
            self.profile_label_var.set(name)
            self._load_mapping_editor()


    def _load_mapping_editor(self):
        name = self.mapping_profile.get() or self.selected_profile.get()
        mapping = self.config_data["profiles"].get(name, {})
        for key, variable in self.mapping_vars.items():
            variable.set(mapping.get(key, "NONE"))


    def _save_mapping(self):
        name = self.mapping_profile.get()
        if name not in self.config_data["profiles"]:
            return

        self.config_data["profiles"][name] = {
            key: variable.get() for key, variable in self.mapping_vars.items()
        }
        self.config_data["active_profile"] = name
        self.selected_profile.set(name)
        self.profile_label_var.set(name)
        self._persist_config()
        self._refresh_profile_list()
        self._show_dialog("Mapping saved", f"Mapping for '{name}' has been saved.")


    def _reset_profile(self):
        name = self.mapping_profile.get()
        if not self._confirm_dialog("Reset profile", f"Reset '{name}' to its default mapping?"):
            return

        defaults = DEFAULT_CONFIG["profiles"].get(name)
        if defaults is None:
            defaults = DEFAULT_CONFIG["profiles"]["Flight"]
        self.config_data["profiles"][name] = dict(defaults)
        self._load_mapping_editor()
        self._persist_config()


    def _create_profile(self):
        name = self._prompt_dialog("Create profile", "Enter a name for the new profile:")
        if not name:
            return
        name = name.strip()
        if not name:
            return
        if name in self.config_data["profiles"]:
            self._show_dialog("Profile exists", "A profile with that name already exists.", "error")
            return

        source = self.selected_profile.get()
        self.config_data["profiles"][name] = dict(self.config_data["profiles"][source])
        self.config_data["active_profile"] = name
        self.selected_profile.set(name)
        self._refresh_profile_list()
        self._load_mapping_editor()
        self._persist_config()


    def _delete_profile(self):
        selection = self.profile_list.curselection()
        if not selection:
            self._show_dialog("Select profile", "Select a profile to delete.")
            return
        name = self.profile_list.get(selection[0]).replace("  (active)", "")
        if len(self.config_data["profiles"]) <= 1:
            self._show_dialog("Cannot delete", "At least one profile must remain.", "warning")
            return
        if not self._confirm_dialog("Delete profile", f"Delete profile '{name}'?"):
            return

        del self.config_data["profiles"][name]
        if self.selected_profile.get() == name:
            self.selected_profile.set(next(iter(self.config_data["profiles"])))
        self.config_data["active_profile"] = self.selected_profile.get()
        self._refresh_profile_list()
        self._load_mapping_editor()
        self._persist_config()


    def _activate_list_profile(self):
        selection = self.profile_list.curselection()
        if not selection:
            return
        name = self.profile_list.get(selection[0]).replace("  (active)", "")
        self.selected_profile.set(name)
        self.config_data["active_profile"] = name
        self.profile_label_var.set(name)
        self.mapping_profile.set(name)
        self._load_mapping_editor()
        self._refresh_profile_list()
        self._persist_config()


    def _persist_config(self):
        try:
            self.config_data["active_profile"] = self.selected_profile.get()
            save_config(self.config_data)
        except Exception as exc:
            self._show_dialog("Save failed", str(exc), "error")

