"""Graphical interface of hgtd-tools (customtkinter).

This module only builds widgets and reacts to user input. Everything that
talks to ProdDB or encodes assembly rules lives in `gui_logic`, which has no
tkinter dependency.

Threading model: slow work (ProdDB requests) runs on worker threads started
by `App._run_task`. Workers never touch a widget; they hand their result to
the Tk main thread through a queue that `App._pump_ui_queue` drains.
"""

import queue
import threading
import tkinter
import traceback
from dataclasses import dataclass
from importlib import metadata

import customtkinter

from hgtd_tools import api, offline, util
from hgtd_tools.app import gui_logic as logic
from hgtd_tools.app.gui_logic import (
    MODE_DU,
    MODE_FT,
    MODE_MA,
    MODE_ML,
    MODE_PEB,
    PLACEHOLDER,
    SELECTION_PLACEHOLDERS,
)
from hgtd_tools.asset_helpers import (
    load_image_from_assets,
    load_image_from_assets_as_b64,
)

customtkinter.set_appearance_mode("System")  # Modes: "System" (standard), "Dark", "Light"
customtkinter.set_default_color_theme("blue")  # Themes: "blue" (standard), "green", "dark-blue"

wrapped_text = util.CustomTextWrapper(width=90)
__version__ = metadata.version("hgtd_tools")


@dataclass(frozen=True)
class GuiConfig:
    """Immutable UI-level constants."""

    title: str = "HGTD Tools"
    geometry: str = "1500x1000"
    default_operation_mode: str = MODE_MA
    fillColor_SU: str = "#f4f4bb"
    fillColor_Slot: str = "#FFFFFF"
    fillColor_SU_Text: str = "#aaaaaa"
    fillColor_InterlockSlot: str = "#840032"  # "#420019"#"#ffaaaa"
    fillColor_AlreadyLoadedSlot: str = "#b4adea"  # "#d9dbff"#"#3066be"#"#00ddff"
    fillColor_ActiveSlot: str = "#edc273"  # "#E5A93B"#"#D4A373"#"#e396df"#"#33ff33"
    fg_active_color: str = "#339941"
    hover_active_color: str = "#228831"
    fg_inactive_color: str = "#555555"
    hover_inactive_color: str = "#444444"
    fg_color_standard_but_red: str = "#cf352e"
    hover_color_standard_but_red: str = "#B02B25"
    progress_color_OK: str = "#007711"
    progress_color_WAIT: str = "#BBAA00"
    progress_color_ERROR: str = "#ff0000"


GUI_CONFIG = GuiConfig()

_MODE_TO_SHORT = {
    MODE_MA: "MA",
    MODE_ML: "ML",
    MODE_DU: "DU",
    MODE_PEB: "PEB",
    MODE_FT: "FT",
}
LAYOUT_BY_MODE = {
    MODE_MA: dict(ma=True, combobox=False, canvas=False, ft=False),
    MODE_ML: dict(ma=False, combobox=True, canvas=True, ft=False),
    MODE_DU: dict(ma=False, combobox=True, canvas=True, ft=False),
    MODE_PEB: dict(ma=False, combobox=True, canvas=False, ft=False),
    MODE_FT: dict(ma=False, combobox=False, canvas=False, ft=True),
}
# Module Assembly branch -> (paged-combobox key, combobox attribute)
_MA_WIDGETS = {
    "Module": ("MA-MO", "combobox_MA_mod_par"),
    "Module Flex": ("MA-MF", "combobox_MA_MF_chi"),
    "HY_HV": ("MA-Hybrid-HV", "combobox_MA_HY_HV_chi"),
    "HY_LV": ("MA-Hybrid-LV", "combobox_MA_HY_LV_chi"),
}
# Module Assembly child branch -> (delete button attribute, label in messages)
_MA_CHILD_UI = {
    "Module Flex": ("button_delete_child_MF", "MF"),
    "HY_HV": ("button_delete_child_HY_HV", "HY HV-side"),
    "HY_LV": ("button_delete_child_HY_LV", "HY LV-side"),
}
_UI_QUEUE_POLL_MS = 50


class ToplevelWindow(customtkinter.CTkToplevel):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.title("HGTD Tools - Help")
        self.geometry("1000x300")

        self.textbox = customtkinter.CTkTextbox(master=self, width=400, wrap="word")
        self.textbox.pack(fill="both", expand=True, padx=10, pady=10)
        self.textbox.insert(
            "0.0",
            "Each Support Unit is oriented in such a way that when looking at its face, the module connectors are at the top (or on the right), and module capacitors are on the bottom (or on the left).\nNote: A back Detector Unit can only be on layer 1 or 2, a front Detector Unit can only be on layer 0 or 3.\n\nToo long dropdown selections are split into chunks, you can select which chunk shall be shown with the arrow buttons. This is to ensure compatibility with more operating systems.\n\nHint: manufacturers for modules should be interpreted as assembly sites. This field is taken live from all manufacturers available in the database and hence does not necessarily agree with the six defined assembly sites.\n\nHint 2: Blue option menus contain static choices (=hardcoded), while grey comboboxes are retrieved dynamically (=from the DB).\n\nHint 3: if you do not pre-select children by trivial attributes like manufacturer or type, the option to choose only not-yet-connected children will be slow, as is has to check from the full set of children. Pre-select with the other options to speed this process up.",
        )
        self.textbox.configure(state="disabled")


class LoginDialog(customtkinter.CTkToplevel):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback
        self.title("HGTD Tools — Login" + offline_title_suffix())
        self.geometry("500x400")

        self.frame_entries = customtkinter.CTkFrame(self)
        self.frame_entries.grid(padx=10, pady=10, sticky="nsew")
        self.frame_entries.grid_columnconfigure(0, weight=1)

        self._build_username_field(row=0)
        self._build_password_field(row=2)
        self._build_totp_field(row=4)
        self._build_auth_button(row=6)

        self.auth_user, self.last_responseText = None, None

    def _build_username_field(self, row):
        self.label_username = customtkinter.CTkLabel(
            self.frame_entries, text="Username (CERN account)", anchor="w"
        )
        self.label_username.grid(row=row, column=0, padx=10, pady=(10, 2), sticky="ew")

        self.username_variable = customtkinter.StringVar(value="")
        self.username_entry = customtkinter.CTkEntry(
            self.frame_entries,
            textvariable=self.username_variable,
            state="normal",
        )
        self.username_entry.grid(row=row + 1, column=0, padx=10, pady=(0, 10), sticky="ew")

    def _build_password_field(self, row):
        self.label_password = customtkinter.CTkLabel(
            self.frame_entries, text="Password", anchor="w"
        )
        self.label_password.grid(row=row, column=0, padx=10, pady=(10, 2), sticky="ew")

        self.password_variable = customtkinter.StringVar(value="")
        self.password_entry = customtkinter.CTkEntry(
            self.frame_entries,
            textvariable=self.password_variable,
            state="normal",
            show="*",
        )
        self.password_entry.grid(row=row + 1, column=0, padx=10, pady=(0, 10), sticky="ew")

    def _build_totp_field(self, row):
        self.label_totp = customtkinter.CTkLabel(
            self.frame_entries,
            text="2FA 6-digit code, if configured (leave empty if you are not using 2FA yet)",
            anchor="w",
        )
        self.label_totp.grid(row=row, column=0, padx=10, pady=(10, 2), sticky="ew")

        self.totp_variable = customtkinter.StringVar(value="")
        self.totp_entry = customtkinter.CTkEntry(
            self.frame_entries, textvariable=self.totp_variable, state="normal"
        )
        self.totp_entry.grid(row=row + 1, column=0, padx=10, pady=(0, 10), sticky="ew")

    def _build_auth_button(self, row):
        self.button_auth = customtkinter.CTkButton(
            self.frame_entries, text="Authenticate me!", command=self.auth
        )
        self.button_auth.grid(row=row, column=0, padx=10, pady=(15, 10))

    def auth(self):
        self.auth_user, self.last_responseText = logic.login(
            self.username_variable.get(),
            self.password_variable.get(),
            self.totp_variable.get(),
        )
        self.callback(self.auth_user, self.last_responseText)
        self.destroy()


# Placeholders shown in the user combobox. NO_USER doubles as the value of
# self.user while nobody is logged in - self.user is *never* None, because
# every ProdDB payload carries it as record_insertion_user.
NO_USER = "None"


def offline_title_suffix():
    """Window-title marker, so an offline session is never mistaken for a real one."""
    return "  [OFFLINE: fake ProdDB, any password works]" if offline.is_enabled() else ""


NEW_USER_PLACEHOLDER = "new..."


class App(customtkinter.CTk):
    # ------------------------------------------------------------------
    # Status line, progress bar, messages
    # ------------------------------------------------------------------

    def _set_api_status(self, ok):
        """Record whether the latest ProdDB request succeeded, color the bar."""
        self.api_status = 1 if ok else 0
        color = GUI_CONFIG.progress_color_OK if ok else GUI_CONFIG.progress_color_ERROR
        self.progressbar.configure(progress_color=color)

    def _show_error(self, prefix, detail=""):
        """Show an error on the info label and stdout."""
        info_text = wrapped_text.fill(
            f"Error: {prefix}\n{detail}" if detail else f"Error: {prefix}"
        )
        print(f">>> {info_text}")
        self.label_info.configure(text=info_text)

    def _show_warning(self, prefix):
        """Show a warning message on the info label and stdout."""
        info_text = wrapped_text.fill(f"Warning: {prefix}")
        print(f">>> {info_text}")
        self.label_info.configure(text=info_text)

    def _show_info(self, prefix):
        """Show a non-error success/info message on the info label and stdout."""
        info_text = wrapped_text.fill(f"Info: {prefix}")
        print(f">>> {info_text}")
        self.label_info.configure(text=info_text)

    def _clear_info(self):
        self.label_info.configure(text=" ")

    def _show_api_failure(self, exc, default="ProdDB API request failed."):
        self._set_api_status(False)
        self._show_error(exc.context or default, exc.detail)

    def _selected_non_placeholders(self, required_values, warning_msg):
        """Returns True if all required values are non-placeholder, False otherwise."""
        if logic.any_placeholder(required_values):
            self._show_warning(warning_msg)
            return False
        self._clear_info()
        return True

    # ------------------------------------------------------------------
    # User
    # ------------------------------------------------------------------

    def _user_is_valid(self):
        """True only for a real, non-placeholder user name."""
        if not isinstance(self.user, str):
            return False
        return self.user.strip() not in ("", NO_USER, NEW_USER_PLACEHOLDER)

    def _require_user(self):
        """The logged-in CERN account, or None after showing an error.

        Every payload written to ProdDB carries a real account name as
        record_insertion_user, so writes start with this check.
        """
        if not self._user_is_valid():
            self._show_error(
                "Please login with your CERN account, because this operation requires a user name."
            )
            return None
        self._clear_info()
        return self.user

    # ------------------------------------------------------------------
    # Background work
    # ------------------------------------------------------------------

    def _post_to_ui(self, fn, *args):
        """Thread-safe: schedule fn(*args) on the Tk main thread."""
        self._ui_queue.put((fn, args))

    def _pump_ui_queue(self):
        """Main thread: run callbacks queued by worker threads."""
        while True:
            try:
                fn, args = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn(*args)
            except Exception:
                traceback.print_exc()
        self._pump_after_id = self.after(_UI_QUEUE_POLL_MS, self._pump_ui_queue)

    def _run_task(self, work, on_done=None, *, on_error=None, error_msg=None):
        """Run `work()` on a worker thread, then `on_done(result)` on the Tk thread.

        `work` must not touch widgets: read everything it needs from the UI
        before calling this, and pass it in through a closure.

        Failures are shown on the info label: `logic.ApiFailure` as an API error
        (red progress bar, `error_msg` overriding the failure's own context),
        `logic.RelationRefused` as a rule violation. `on_error()` then runs on
        the Tk thread so the caller can reset its state.
        """

        def worker():
            try:
                result = work()
            except logic.RelationRefused as e:
                self._post_to_ui(self._task_refused, e, on_error)
            except logic.ApiFailure as e:
                self._post_to_ui(self._task_failed, e, on_error, error_msg)
            except Exception as e:
                traceback.print_exc()
                self._post_to_ui(
                    self._task_failed,
                    logic.ApiFailure(repr(e), context="Unexpected error."),
                    on_error,
                    None,
                )
            else:
                self._post_to_ui(self._task_succeeded, result, on_done)

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        self._update_progressbar(thread)
        return thread

    def _task_succeeded(self, result, on_done):
        self._set_api_status(True)
        if on_done is not None:
            on_done(result)

    def _task_failed(self, exc, on_error, error_msg):
        self._set_api_status(False)
        self._show_error(error_msg or exc.context or "ProdDB API request failed.", exc.detail)
        if on_error is not None:
            on_error()

    def _task_refused(self, exc, on_error):
        self._set_api_status(True)  # the API answered fine, the rules said no
        self._show_error(str(exc))
        if on_error is not None:
            on_error()

    def _run_write(self, plan_fn, on_done=None, *, success_msg=None, error_msg=None):
        """Plan (worker) -> confirm (Tk) -> execute (worker) -> on_done(plan) (Tk).

        Only one write runs at a time; a second click while one is in flight
        is rejected instead of racing it.
        """
        if self._write_in_progress:
            self._show_warning("Another database change is still running, please wait.")
            return
        self._write_in_progress = True

        def release():
            self._write_in_progress = False

        def planned(plan):
            c = plan.confirmation
            if c is not None and not self._confirm_by_typing(c.prompt, c.expected):
                release()
                if c.decline_message:
                    self._show_warning(c.decline_message)
                return
            self._run_task(
                lambda: (logic.execute_plan(plan), plan)[1],
                executed,
                on_error=release,
                error_msg=error_msg,
            )

        def executed(plan):
            release()
            if success_msg:
                self._show_info(success_msg)
            if plan.warnings:
                n = len(plan.warnings)
                header = f"{n} issue(s) while writing to ProdDB:" if n > 1 else ""
                self._show_warning("\n".join([header, *plan.warnings] if header else plan.warnings))
            if on_done is not None:
                on_done(plan)

        self._run_task(plan_fn, planned, on_error=release, error_msg=error_msg)

    def _confirm_by_typing(self, prompt, expected="OVERWRITE"):
        """Show an input dialog and return whether the user typed `expected` exactly."""
        dialog = customtkinter.CTkInputDialog(text=prompt, title="Confirm dialog")
        return dialog.get_input() == expected

    def _update_progressbar(self, thread):
        """Continously move progressbar, and update its color."""
        if thread.is_alive():
            self.progressbar.step()
            self.after(250, self._update_progressbar, thread)
            self.progressbar.configure(progress_color=GUI_CONFIG.progress_color_WAIT)
        else:
            self.progressbar.set(1)
            if self.api_status == 0:
                self.progressbar.configure(progress_color=GUI_CONFIG.progress_color_ERROR)
            else:
                self.progressbar.configure(progress_color=GUI_CONFIG.progress_color_OK)

    # ------------------------------------------------------------------
    # Startup
    # ------------------------------------------------------------------

    def _check_version_against_upstream(self):
        """Compare local __version__ to upstream, mark the credits if outdated."""
        try:
            upstream_version = logic.fetch_upstream_version()
        except logic.ApiFailure as e:
            self._show_api_failure(e)
            return
        self._set_api_status(True)
        status = logic.compare_versions(self.my_version, upstream_version)
        if status == "rc":
            print(f"This is Release Candidate {self.my_version}.")
            print(f"Latest published release: {upstream_version}.")
        elif status == "outdated":
            print("You are not running the most recent release.")
            print(f"Yours: {self.my_version}; latest published: {upstream_version}.")
            print("Consider updating to a new release, following these instructions:")
            print("https://hgtd-tools.docs.cern.ch/getting_started/update/")
            self.version_full_text = self.version_full_text + "\noutdated release, please update"
            self.label_credits.configure(text=self.version_full_text)
        else:
            print(f"You are running the most recent release {self.my_version}. Enjoy!")

    def _init_state(self):
        """Per-mode runtime state (no widgets)."""
        self.parent_choices = logic.EMPTY_CHOICES
        self.child_choices = logic.EMPTY_CHOICES
        self.ft_choices = logic.EMPTY_CHOICES
        self.ma_choices = {b: logic.EMPTY_CHOICES for b in logic.MA_BRANCHES}
        self.du_state = None  # logic.DUState of the DU on the canvas
        self.peb_type = None
        self.clicked_module = None  # DU -> Module relation clicked on the canvas
        self.ft_slot_relations = []
        self.ma_child_relations = {b: [] for b in _MA_CHILD_UI}
        self.module_children = logic.ModuleChildren()
        self.ft_filter = ""
        self.combined_slot = ""
        self._pending_slow_warning = False

    def _build_sidebar_logo(self):
        """Top-of-sidebar app logo + version / author line."""
        self.label_logo = customtkinter.CTkLabel(
            self.frame_sidebar_left,
            text="HGTD Tools",
            font=customtkinter.CTkFont(size=20, weight="bold"),
        )
        self.label_logo.grid(row=0, column=0, padx=10, pady=(10, 5), columnspan=2)

        self.my_version = __version__
        self.version_full_text = f"v{self.my_version} - December 2026\nAnnika Stein (JGU Mainz)"
        self.label_credits = customtkinter.CTkLabel(
            self.frame_sidebar_left, text=self.version_full_text
        )
        self.label_credits.grid(row=1, column=0, padx=10, pady=5, columnspan=2)

    def _build_sidebar_progress(self):
        """Label + progress bar reflecting the latest ProdDB API request."""
        self.label_progress = customtkinter.CTkLabel(
            self.frame_sidebar_left, text="API Request Status"
        )
        self.label_progress.grid(row=2, column=0, padx=10, pady=5, columnspan=2)

        self.progressbar = customtkinter.CTkProgressBar(
            self.frame_sidebar_left,
            orientation="horizontal",
            progress_color=GUI_CONFIG.progress_color_OK,
        )
        self.progressbar.grid(row=3, column=0, padx=10, pady=5, columnspan=2)
        self.progressbar.set(1)

    def _build_sidebar_operation_mode(self):
        """Five buttons that switch the tool between the operation modes."""
        self.frame_operation_mode = customtkinter.CTkFrame(self.frame_sidebar_left)
        self.frame_operation_mode.grid(
            row=4,
            column=0,
            padx=5,
            pady=(10, 5),
            sticky="nsew",
            columnspan=2,
        )
        self.frame_operation_mode.grid_columnconfigure((0, 1), weight=1)

        self.operation_mode = GUI_CONFIG.default_operation_mode
        self.operation_mode_buttons = {}

        header = customtkinter.CTkLabel(
            self.frame_operation_mode,
            text="Operation Mode",
            font=customtkinter.CTkFont(size=16, weight="bold"),
        )
        header.grid(row=0, column=0, padx=10, pady=5, columnspan=2)

        default_short = _MODE_TO_SHORT[GUI_CONFIG.default_operation_mode]
        for i, (mode_id, short_id) in enumerate(_MODE_TO_SHORT.items(), start=1):
            btn = customtkinter.CTkButton(
                self.frame_operation_mode,
                text=mode_id,
                command=lambda m=mode_id: self.select_operation_mode_reload(m),
                **self._button_colors(short_id == default_short),
            )
            btn.grid(
                row=i,
                column=0,
                padx=5,
                pady=(2, 0),
                sticky="nsew",
                columnspan=2,
            )
            self.operation_mode_buttons[short_id] = btn

    def _update_sidebar_operation_modes(self, value):
        """Change which operation mode displays as (in-)active."""
        active_short = _MODE_TO_SHORT[value]
        for short_id, btn in self.operation_mode_buttons.items():
            btn.configure(**self._button_colors(short_id == active_short))

    def _button_colors(self, is_active: bool) -> dict:
        return {
            "fg_color": (GUI_CONFIG.fg_active_color if is_active else GUI_CONFIG.fg_inactive_color),
            "hover_color": (
                GUI_CONFIG.hover_active_color if is_active else GUI_CONFIG.hover_inactive_color
            ),
        }

    def _build_sidebar_useful_links(self):
        """External links panel: DB frontend, docs, gitlab, mattermost, etc."""
        self.frame_useful_links = customtkinter.CTkFrame(self.frame_sidebar_left)
        self.frame_useful_links.grid(
            row=5,
            column=0,
            padx=5,
            pady=5,
            sticky="nsew",
            columnspan=2,
        )
        self.frame_useful_links.grid_columnconfigure((0, 1), weight=1)

        header = customtkinter.CTkLabel(
            self.frame_useful_links,
            text="Useful Links",
            font=customtkinter.CTkFont(size=16, weight="bold"),
        )
        header.grid(row=0, column=0, padx=10, pady=5, columnspan=2)

        # Each entry: (button_text, url) — all use the helper from util
        links = [
            ("DB Frontend", api.frontendUrlPrefix),
            (
                "SN Decoder/Encoder",
                "https://annika-stein.web.cern.ch/module_mockup/serialnumber.html",
            ),
            ("ProdDB Documentation", "https://hgtd-database.docs.cern.ch/"),
            (
                "HGTD Tools Support",
                "https://mattermost.web.cern.ch/atlas-hgtd/channels/hgtd-tools-support",
            ),
            ("ProdDB Meetings", "https://indico.cern.ch/category/9458/"),
            ("hgtd-tools gitlab", "https://gitlab.cern.ch/anstein/hgtd-tools"),
            ("hgtd-tools Documentation", "https://hgtd-tools.docs.cern.ch/"),
            ("Nightly Reports", "https://hgtd-tools-internal.web.cern.ch/"),
        ]
        for i, (text, url) in enumerate(links, start=1):
            btn = customtkinter.CTkButton(
                self.frame_useful_links,
                text=text,
                command=lambda u=url: util.open_webbrowser_with_url(u, noExtraPrefix=True),
                fg_color=GUI_CONFIG.fg_inactive_color,
                hover_color=GUI_CONFIG.hover_inactive_color,
            )
            btn.grid(
                row=i,
                column=0,
                padx=5,
                pady=(2, 0),
                sticky="nsew",
                columnspan=2,
            )

    def _build_sidebar_user_and_appearance(self):
        """User selector, theme picker, UI scaling — three option-menus in a row."""
        self._build_user_selector(row=8)
        self._build_appearance_mode(row=9)
        self._build_ui_scaling(row=10)

    def _build_user_selector(self, row):
        """Label and user selection menu."""
        label = customtkinter.CTkLabel(self.frame_sidebar_left, text="User:", anchor="e")
        label.grid(row=row, column=0, padx=5, pady=5)

        self.optionmenu_user = customtkinter.CTkOptionMenu(
            self.frame_sidebar_left,
            values=["None", "new..."],
            command=self.change_user_event,
            width=60,
        )
        self.optionmenu_user.grid(row=row, column=1, padx=5, pady=5)
        self.optionmenu_user.set("None")
        self.user_window = None  # lazily-created login window

    def _build_appearance_mode(self, row):
        """Label and appearance mode menu."""
        label = customtkinter.CTkLabel(self.frame_sidebar_left, text="Theme:", anchor="e")
        label.grid(row=row, column=0, padx=5, pady=5)

        self.optionmenu_appearance_mode = customtkinter.CTkOptionMenu(
            self.frame_sidebar_left,
            values=["Light", "Dark", "System"],
            command=self.change_appearance_mode_event,
            width=60,
        )
        self.optionmenu_appearance_mode.grid(row=row, column=1, padx=5, pady=5)
        self.optionmenu_appearance_mode.set("System")

    def _build_ui_scaling(self, row):
        """Label and UI scaling menu."""
        label = customtkinter.CTkLabel(self.frame_sidebar_left, text="UI Scaling:", anchor="e")
        label.grid(row=row, column=0, padx=5, pady=5)

        self.optionmenu_scaling = customtkinter.CTkOptionMenu(
            self.frame_sidebar_left,
            values=["80%", "90%", "100%", "110%", "120%"],
            command=self.change_scaling_event,
            width=60,
        )
        self.optionmenu_scaling.grid(row=row, column=1, padx=5, pady=5)
        self.optionmenu_scaling.set("100%")

    def _build_sidebar_help_and_close(self):
        """Help (green) + Close (red) buttons at the bottom of the sidebar."""
        self.help_image = customtkinter.CTkImage(
            load_image_from_assets("circle-question.png"), size=(20, 20)
        )
        self.btnHelp = customtkinter.CTkButton(
            self.frame_sidebar_left,
            image=self.help_image,
            text="Help",
            compound="left",
            fg_color=GUI_CONFIG.fg_active_color,
            hover_color=GUI_CONFIG.hover_active_color,
            command=self.help,
            width=60,
        )
        self.btnHelp.grid(row=11, column=0, pady=10, padx=5, columnspan=2)
        self.help_window = None  # lazily-created help window

        self.exit_image = customtkinter.CTkImage(
            load_image_from_assets("right-from-bracket-solid.png"), size=(20, 20)
        )
        self.btnLogout = customtkinter.CTkButton(
            self.frame_sidebar_left,
            image=self.exit_image,
            text="Close",
            compound="left",
            fg_color=GUI_CONFIG.fg_color_standard_but_red,
            hover_color=GUI_CONFIG.hover_color_standard_but_red,
            command=self.exit,
            width=60,
        )
        self.btnLogout.grid(row=12, column=0, pady=10, padx=5, columnspan=2)

    def _build_sidebar(self):
        """Create the left sidebar frame and populate it in sub-steps."""
        self.frame_sidebar_left = customtkinter.CTkFrame(self, corner_radius=0)
        self.frame_sidebar_left.grid(row=0, column=0, rowspan=4, sticky="nsew")
        self.frame_sidebar_left.grid_columnconfigure((0, 1), weight=1)
        self.frame_sidebar_left.grid_rowconfigure(5, weight=1)

        self._build_sidebar_logo()
        self._build_sidebar_progress()
        self._build_sidebar_operation_mode()
        self._build_sidebar_useful_links()
        self._build_sidebar_user_and_appearance()
        self._build_sidebar_help_and_close()

    def _reset_runtime_state(self):
        """Wipe per-mode runtime state. Called on every operation-mode change."""
        self._init_state()

        # Module-level buttons
        self.button_inspect_clicked.configure(text="INSPECT CLICKED MODULE", state="disabled")
        self.button_delete_clicked.configure(text="UNLOAD CLICKED MODULE", state="disabled")
        self.button_delete_child_MF.configure(state="disabled")
        self.button_delete_child_HY_HV.configure(state="disabled")
        self.button_delete_child_HY_LV.configure(state="disabled")

        # DA-family comboboxes + optionmenus
        self.combobox_par_type.set(PLACEHOLDER)
        self.combobox_chi_type.set(PLACEHOLDER)
        self.optionmenu_child_conn.set("All children")
        self.optionmenu_ft_conn.set("All FTs")
        self.combobox_child_manu.set("All manufacturers")

        # MA-family comboboxes + optionmenus
        self.combobox_MA_mod_par_manu.set("All manufacturers")
        self.combobox_MA_mod_par_loc.set("All locations")
        self.combobox_MA_MF_child_loc.set("All locations")
        self.combobox_MA_HY_HV_child_loc.set("All locations")
        self.combobox_MA_HY_LV_child_loc.set("All locations")
        self.optionmenu_MA_mod_par_conn.set("No filter")
        self.optionmenu_MA_child_MF_conn.set("All children")
        self.optionmenu_MA_child_HY_HV_conn.set("All children")
        self.optionmenu_MA_child_HY_LV_conn.set("All children")

        # Progress + canvas
        self.progressbar.set(0)
        self._clear_info()
        self.canvas.delete("all")

    def _build_paged_combobox(
        self,
        parent,
        *,
        key: str,
        command,
        legacy_attr: str,
        show_label=None,
        row: int = 0,
        column: int = 0,
        columnspan: int = 1,
        padx: int = 10,
        pady: int = 10,
        sticky: str = "ns",
        initial_values=("Nothing",),
        placeholder: str = "- Select -",
        width: int = 200,
        readonly: bool = True,
        initial_chunks=None,
    ):
        """Build a paginated combobox group."""
        frame = customtkinter.CTkFrame(parent)
        frame.grid(
            row=row,
            column=column,
            padx=padx,
            pady=pady,
            columnspan=columnspan,
            sticky=sticky,
        )

        page_label = customtkinter.CTkLabel(frame, text="page 0/0")
        page_label.grid(row=0, column=0, padx=(10, 5), pady=5, sticky="nsew")

        btn_left = customtkinter.CTkButton(
            frame,
            text="<",
            width=30,
            command=lambda k=key: self.button_combobox_paginationButton_click(k, "L"),
        )
        btn_left.grid(row=0, column=1, padx=5, pady=5)

        cb = customtkinter.CTkComboBox(
            frame,
            values=list(initial_values),
            command=command,
            state="readonly" if readonly else "normal",
            width=width,
        )
        cb.grid(row=0, column=2, padx=0, pady=5, sticky="nsew")
        cb.set(placeholder)

        btn_right = customtkinter.CTkButton(
            frame,
            text=">",
            width=30,
            command=lambda k=key: self.button_combobox_paginationButton_click(k, "R"),
        )
        btn_right.grid(row=0, column=3, padx=5, pady=5)

        self.paged_comboboxes[key] = {
            "frame": frame,
            "page_label": page_label,
            "btn_left": btn_left,
            "combobox": cb,
            "btn_right": btn_right,
            "label": show_label,
            "shown_page": 0,
            "n_pages": 0,
            "chunks": list(initial_chunks or []),
        }

        setattr(self, legacy_attr, cb)
        return frame, page_label, cb

    def _set_pagination(self, key, *, chunks, n_pages, shown_page=1, visible=True):
        """Update consolidated state for paginated combobox `key`.

        Optionally show the parent label + pagination frame in the same call.
        """
        state = self.paged_comboboxes[key]
        state["chunks"] = list(chunks)
        state["n_pages"] = n_pages
        state["shown_page"] = 0 if n_pages == 0 else shown_page
        state["page_label"].configure(text=f"page {state['shown_page']}/{n_pages}")

        cb = state["combobox"]
        if n_pages > 0:
            cb.configure(values=chunks[shown_page - 1])
        else:
            cb.configure(values=[])
        cb.set("- Select -")

        if visible:
            if state["label"] is not None:
                state["label"].grid()
            state["frame"].grid()
        else:
            if state["label"] is not None:
                state["label"].grid_remove()
            state["frame"].grid_remove()

    def _show_paged_combobox(self, key, *, visible: bool):
        """Show or hide the parent label + pagination frame for `key`."""
        state = self.paged_comboboxes[key]
        if state["label"] is not None:
            (state["label"].grid if visible else state["label"].grid_remove)()
        (state["frame"].grid if visible else state["frame"].grid_remove)()

    def _apply_layout(self):
        """Show/hide the four top-level regions for the current operation_mode."""
        flags = LAYOUT_BY_MODE.get(self.operation_mode)
        if flags is None:
            return
        self.frame_ma.grid() if flags["ma"] else self.frame_ma.grid_remove()
        (self.frame_combobox.grid() if flags["combobox"] else self.frame_combobox.grid_remove())
        self.label_canvas.grid() if flags["canvas"] else self.label_canvas.grid_remove()
        self.canvas.grid() if flags["canvas"] else self.canvas.grid_remove()
        self.label_info.grid()  # always
        self.frame_ft_rel.grid() if flags["ft"] else self.frame_ft_rel.grid_remove()

    def __init__(self):
        """Initialize GUI window, in Module Assembly mode, default variables."""
        super().__init__()

        # === window-level configuration ===
        self.title(GUI_CONFIG.title + offline_title_suffix())
        self.geometry(GUI_CONFIG.geometry)
        icon = tkinter.PhotoImage(data=load_image_from_assets_as_b64("windowIcon.png"))
        self.wm_iconbitmap()
        self.iconphoto(True, icon)

        # === root-level grid ===
        self.grid_columnconfigure((0, 1, 2), weight=1)
        self.grid_rowconfigure((0, 1), weight=1)

        # === build the left sidebar in one call ===
        self._build_sidebar()

        # create main frame with widgets (column w.r.t. root >= 1)
        self.frame_main = customtkinter.CTkFrame(self)
        self.frame_main.grid(
            row=0, column=1, rowspan=1, columnspan=2, padx=10, pady=10, sticky="nsew"
        )
        self.frame_main.grid_columnconfigure((0, 1), weight=1)
        self.frame_main.grid_rowconfigure(1, weight=1)

        self.paged_comboboxes = {}

        # ********************************************
        #
        # === Parent/Child selection for ML/DU/PEB ===
        #
        # ********************************************

        # left sub widget: form
        self.frame_combobox = customtkinter.CTkFrame(self.frame_main, width=600)
        self.frame_combobox.grid(row=0, column=0, padx=5, pady=5, sticky="nsew", rowspan=2)
        self.frame_combobox.grid_columnconfigure((0, 1), weight=1)

        # parent
        self.frame_parent = customtkinter.CTkFrame(self.frame_combobox)
        self.frame_parent.grid(row=0, column=0, padx=5, pady=5, sticky="nsew", columnspan=2)
        self.frame_parent.grid_columnconfigure((0, 1), weight=1)

        self.label_combobox_parent_T = customtkinter.CTkLabel(
            self.frame_parent, text="Parent Part Type: Detector Unit"
        )
        self.label_combobox_parent_T.grid(
            row=0, column=0, padx=10, pady=(5, 0), columnspan=2, sticky="nsew"
        )

        self.label_combobox_par_type = customtkinter.CTkLabel(self.frame_parent, text="DU type")
        self.label_combobox_par_type.grid(row=1, column=0, padx=10, pady=(5, 0), sticky="nsew")

        self._build_paged_combobox(
            self.frame_parent,
            row=1,
            column=1,
            key="DA-par-type",
            command=self.combobox_par_type_event_select,
            legacy_attr="combobox_par_type",
            show_label=self.label_combobox_par_type,
            initial_values=["All DU types"],
            width=200,
            readonly=True,
            padx=10,
            pady=(10, 5),
            sticky="nsew",
        )

        # === Parent Part SN ===
        self.label_combobox_parent = customtkinter.CTkLabel(
            self.frame_parent, text="Parent Part SN"
        )
        self.label_combobox_parent.grid(row=2, column=0, padx=10, pady=(5, 0), sticky="nsew")

        self._build_paged_combobox(
            self.frame_parent,
            row=2,
            column=1,
            key="DA-par-SN",
            command=self.combobox_p_c_event_select,
            legacy_attr="combobox_parent",
            show_label=self.label_combobox_parent,
            initial_values=["Detector Unit", "Detector"],
            readonly=True,
            padx=10,
            pady=(10, 5),
            sticky="nsew",
        )

        self.button_inspect_parent = customtkinter.CTkButton(
            self.frame_parent,
            text="INSPECT PARENT",
            command=self.button_inspect_parent_event_click,
        )
        self.button_inspect_parent.grid(row=3, column=1, padx=10, pady=(10, 5))

        # child
        self.frame_child = customtkinter.CTkFrame(self.frame_combobox)
        self.frame_child.grid(row=1, column=0, padx=5, pady=5, sticky="nsew", columnspan=2)
        self.frame_child.grid_columnconfigure((0, 1), weight=1)

        self.label_combobox_child_T = customtkinter.CTkLabel(
            self.frame_child, text="Child Part Type: Module"
        )
        self.label_combobox_child_T.grid(
            row=0, column=0, padx=10, pady=(5, 0), columnspan=2, sticky="nsew"
        )

        self.optionmenu_child_conn = customtkinter.CTkOptionMenu(
            self.frame_child,
            values=["Not yet connected children", "All children"],
            command=self.change_child_conn_event,
            width=250,
        )
        self.optionmenu_child_conn.grid(row=1, column=0, padx=5, pady=10)
        self.optionmenu_child_conn.set("All children")
        self.combobox_child_manu = customtkinter.CTkComboBox(
            self.frame_child,
            values=["All manufacturers"],
            command=self.combobox_child_manu_event,
            width=250,
        )
        self.combobox_child_manu.grid(row=1, column=1, padx=5, pady=10)
        self.combobox_child_manu.set("All manufacturers")  # ToDo: change values depending on mode

        # === Child Part Type ===
        self._build_paged_combobox(
            self.frame_child,
            row=1,
            column=1,
            key="DA-chi-type",
            command=self.combobox_chi_type_event_select,
            legacy_attr="combobox_chi_type",
            show_label=None,
            initial_values=["All DU types"],
            readonly=True,
            padx=10,
            pady=(10, 5),
            sticky="nsew",
        )
        # Initially hidden — becomes visible once mode is switched.
        self._show_paged_combobox("DA-chi-type", visible=False)

        self.label_combobox_child = customtkinter.CTkLabel(self.frame_child, text="Child Part SN")
        self.label_combobox_child.grid(
            row=2, column=0, padx=10, pady=(5, 0), columnspan=2, sticky="nsew"
        )

        self.frame_child_SN_filter = customtkinter.CTkFrame(self.frame_child)
        self.frame_child_SN_filter.grid(row=3, column=0, padx=10, pady=(10, 5), sticky="nsew")
        self.variable_child_SN_filter = customtkinter.StringVar(value="")
        self.entry_child_SN_filter = customtkinter.CTkEntry(
            self.frame_child_SN_filter, textvariable=self.variable_child_SN_filter
        )
        self.entry_child_SN_filter.grid(row=0, column=0, padx=5, pady=5, sticky="nsew")
        self.filter_image = customtkinter.CTkImage(
            load_image_from_assets("searchIcon.png"), size=(20, 20)
        )
        self.btn_child_filter_SN = customtkinter.CTkButton(
            self.frame_child_SN_filter,
            image=self.filter_image,
            text="Filter SN",
            compound="left",
            command=lambda: self.button_onclick_event_filter_child_SN("generic child"),
            width=60,
        )
        self.btn_child_filter_SN.grid(row=0, column=1, padx=5, pady=5, columnspan=2)

        self._build_paged_combobox(
            self.frame_child,
            row=3,
            column=1,
            key="DA-chi-SN",
            command=self.combobox_p_c_event_select,
            legacy_attr="combobox_child",
            show_label=self.label_combobox_child,
            initial_values=["Module", "Detector Unit"],
            readonly=True,
            padx=10,
            pady=(10, 5),
            sticky="nsew",
        )

        self.button_inspect_child = customtkinter.CTkButton(
            self.frame_child,
            text="INSPECT CHILD",
            command=self.button_inspect_child_event_click,
        )
        self.button_inspect_child.grid(row=4, column=1, padx=10, pady=(10, 5))

        # position / click
        self.frame_position = customtkinter.CTkFrame(self.frame_combobox)
        self.frame_position.grid(row=2, column=0, padx=5, pady=5, sticky="nsew", columnspan=2)
        self.frame_position.grid_columnconfigure((0, 1), weight=1)

        self.label_position = customtkinter.CTkLabel(
            self.frame_position, text="Position (derived from canvas interaction)"
        )
        self.label_position.grid(row=6, column=0, padx=10, pady=(5, 0), sticky="nsew")

        self.position_variable = customtkinter.StringVar(value="- automatic -")
        self.position_entry = customtkinter.CTkEntry(
            self.frame_position, textvariable=self.position_variable, state="disabled"
        )
        self.position_entry.grid(row=6, column=1, padx=10, pady=(10, 5), sticky="nsew")

        self.button_add = customtkinter.CTkButton(
            self.frame_position,
            text="ADD PARTS TREE",
            command=self.button_add_event_click,
        )
        self.button_add.grid(row=7, column=1, padx=10, pady=(10, 5))

        self.frame_clicked_position = customtkinter.CTkFrame(self.frame_position)
        self.frame_clicked_position.grid(
            row=9, column=0, padx=5, pady=5, sticky="nsew", columnspan=2
        )
        self.frame_clicked_position.grid_columnconfigure((0, 1), weight=1)

        self.button_inspect_clicked = customtkinter.CTkButton(
            self.frame_clicked_position,
            text="INSPECT CLICKED MODULE",
            command=self.button_inspect_clicked_event_click,
            state="disabled",
        )
        self.button_inspect_clicked.grid(row=0, column=1, padx=10, pady=(10, 5))

        self.button_delete_clicked = customtkinter.CTkButton(
            self.frame_clicked_position,
            text="UNLOAD CLICKED MODULE",
            command=self.button_delete_clicked_event_click,
            state="disabled",
            fg_color=GUI_CONFIG.fg_color_standard_but_red,
            hover_color=GUI_CONFIG.hover_color_standard_but_red,
        )
        self.button_delete_clicked.grid(row=0, column=0, padx=10, pady=(10, 5))

        # right sub widget: canvas containing DUs to click on
        self.label_canvas = customtkinter.CTkLabel(
            self.frame_main, text="Interactive canvas: accepting user click"
        )
        self.label_canvas.grid(row=0, column=1, padx=10, pady=10, sticky="nsew")
        self.canvas = customtkinter.CTkCanvas(
            self.frame_main, width=500, height=700, background="white"
        )
        self.canvas.grid(row=1, column=1, padx=10, pady=10, sticky="nsew")
        self.canvas.bind("<Button-1>", self.canvas_event_click)

        # *********************************************
        #
        # === Module Assembly with MF, Hybrid HV/LV ===
        #
        # *********************************************

        self.frame_ma = customtkinter.CTkFrame(self.frame_main)
        self.frame_ma.grid(row=0, column=0, padx=5, pady=5, sticky="nsew", rowspan=2, columnspan=3)
        #
        # === 1st line ===
        #
        self.frame_module_parent = customtkinter.CTkFrame(self.frame_ma)
        self.frame_module_parent.grid(row=0, column=0, padx=5, pady=5, columnspan=2)

        self.frame_module_parent_selection = customtkinter.CTkFrame(self.frame_module_parent)
        self.frame_module_parent_selection.grid(row=0, column=0, padx=5, pady=5, columnspan=1)
        self.frame_module_parent_selection.grid_columnconfigure((0, 1, 2), weight=1)

        self.label_module_parent = customtkinter.CTkLabel(
            self.frame_module_parent_selection, text="Parent Module"
        )
        self.label_module_parent.grid(row=0, column=0, padx=5, pady=(5, 0), columnspan=3)
        self.label_module_parent_manu = customtkinter.CTkLabel(
            self.frame_module_parent_selection, text="Manufacturer"
        )
        self.label_module_parent_manu.grid(row=1, column=0, padx=5, pady=(5, 0), columnspan=1)
        self.label_module_parent_loc = customtkinter.CTkLabel(
            self.frame_module_parent_selection, text="Location"
        )
        self.label_module_parent_loc.grid(row=1, column=1, padx=5, pady=(5, 0), columnspan=1)
        self.label_module_parent_conn = customtkinter.CTkLabel(
            self.frame_module_parent_selection, text="Connection status"
        )
        self.label_module_parent_conn.grid(row=1, column=2, padx=5, pady=(5, 0), columnspan=1)
        self.label_module_parent_SN = customtkinter.CTkLabel(
            self.frame_module_parent_selection, text="Parent SN"
        )
        self.label_module_parent_SN.grid(row=3, column=0, padx=5, pady=(5, 0), columnspan=3)

        self.combobox_MA_mod_par_manu = customtkinter.CTkComboBox(
            self.frame_module_parent_selection,
            values=["All manufacturers"],
            command=self.change_MA_parent_Mod_filter_event,
            width=250,
        )
        self.combobox_MA_mod_par_manu.grid(row=2, column=0, padx=5, pady=5)
        self.combobox_MA_mod_par_manu.set("All manufacturers")

        self.combobox_MA_mod_par_loc = customtkinter.CTkComboBox(
            self.frame_module_parent_selection,
            values=["All locations"],
            command=self.change_MA_parent_Mod_filter_event,
            width=250,
        )
        self.combobox_MA_mod_par_loc.grid(row=2, column=1, padx=5, pady=5)
        self.combobox_MA_mod_par_loc.set("All locations")
        self.optionmenu_MA_mod_par_conn = customtkinter.CTkOptionMenu(
            self.frame_module_parent_selection,
            values=["Needs children", "No filter"],
            command=self.change_MA_parent_Mod_filter_event,
            width=170,
        )
        self.optionmenu_MA_mod_par_conn.grid(row=2, column=2, padx=5, pady=5, columnspan=2)
        self.optionmenu_MA_mod_par_conn.set("No filter")

        self.frame_module_parent_SN_filter = customtkinter.CTkFrame(
            self.frame_module_parent_selection
        )
        self.frame_module_parent_SN_filter.grid(row=4, column=0, padx=10, pady=10, sticky="nsew")
        self.variable_module_parent_SN_filter = customtkinter.StringVar(value="")
        self.entry_module_parent_SN_filter = customtkinter.CTkEntry(
            self.frame_module_parent_SN_filter,
            textvariable=self.variable_module_parent_SN_filter,
        )
        self.entry_module_parent_SN_filter.grid(row=0, column=0, padx=5, pady=5, sticky="nsew")
        self.filter_image = customtkinter.CTkImage(
            load_image_from_assets("searchIcon.png"), size=(20, 20)
        )
        self.btn_module_parent_filter_SN = customtkinter.CTkButton(
            self.frame_module_parent_SN_filter,
            image=self.filter_image,
            text="Filter SN",
            compound="left",
            command=lambda: self.button_onclick_event_filter_parent_SN("Module"),
            width=60,
        )
        self.btn_module_parent_filter_SN.grid(row=0, column=1, padx=5, pady=5)

        self._build_paged_combobox(
            self.frame_module_parent_selection,
            key="MA-MO",
            command=self.combobox_MA_mod_event_select,
            legacy_attr="combobox_MA_mod_par",
            row=4,
            column=1,
            padx=10,
            pady=10,
            sticky="nsew",
        )

        self.button_inspect_parent_module = customtkinter.CTkButton(
            self.frame_module_parent_selection,
            text="INSPECT MODULE",
            command=self.button_inspect_parent_module_event_click,
        )
        self.button_inspect_parent_module.grid(row=4, column=2, padx=5, pady=5)

        self.module_image = customtkinter.CTkImage(
            load_image_from_assets("Module.png"),
            size=(1920 / 7, (1920 / 7) * 1080 / 1920),
        )
        self.label_module_image_in = customtkinter.CTkLabel(
            self.frame_module_parent, text="", image=self.module_image
        )
        self.label_module_image_in.grid(row=0, column=1, padx=15, pady=15, sticky="nsew", rowspan=4)

        #
        # === 2nd line ===
        #
        self.frame_module_children = customtkinter.CTkFrame(self.frame_ma)
        self.frame_module_children.grid(
            row=1, column=0, padx=5, pady=5, sticky="nsew", columnspan=3
        )
        self.frame_module_children.grid_columnconfigure((0, 1, 2), weight=1)

        #
        # === Module Flex ===
        #
        self.frame_module_flex_child = customtkinter.CTkFrame(self.frame_module_children)
        self.frame_module_flex_child.grid(row=1, column=0, padx=5, pady=5, sticky="nsew")
        self.frame_module_flex_child.grid_columnconfigure((0, 1), weight=1)

        self.label_module_flex_child = customtkinter.CTkLabel(
            self.frame_module_flex_child, text="Child Module Flex"
        )
        self.label_module_flex_child.grid(row=0, column=0, padx=5, pady=(5, 0), columnspan=2)
        self.label_module_flex_child_loc = customtkinter.CTkLabel(
            self.frame_module_flex_child, text="Location"
        )
        self.label_module_flex_child_loc.grid(row=1, column=0, padx=5, pady=(5, 0), columnspan=2)
        self.combobox_MA_MF_child_loc = customtkinter.CTkComboBox(
            self.frame_module_flex_child,
            values=["All locations"],
            command=self.change_MA_child_MF_filter_event,
            width=250,
        )
        self.combobox_MA_MF_child_loc.grid(row=2, column=0, padx=5, pady=5, columnspan=2)
        self.combobox_MA_MF_child_loc.set("All locations")
        self.label_module_flex_child_conn = customtkinter.CTkLabel(
            self.frame_module_flex_child, text="Connection status"
        )
        self.label_module_flex_child_conn.grid(row=3, column=0, padx=5, pady=(5, 0), columnspan=2)
        self.optionmenu_MA_child_MF_conn = customtkinter.CTkOptionMenu(
            self.frame_module_flex_child,
            values=["Not yet connected children", "All children"],
            command=self.change_MA_child_MF_filter_event,
            width=250,
        )
        self.optionmenu_MA_child_MF_conn.grid(row=4, column=0, padx=5, pady=5, columnspan=2)
        self.optionmenu_MA_child_MF_conn.set("All children")
        self.label_module_flex_child_SN = customtkinter.CTkLabel(
            self.frame_module_flex_child, text="Module Flex SN"
        )
        self.label_module_flex_child_SN.grid(row=5, column=0, padx=5, pady=(5, 0), columnspan=2)

        self.frame_child0_SN_filter = customtkinter.CTkFrame(self.frame_module_flex_child)
        self.frame_child0_SN_filter.grid(
            row=6, column=0, padx=10, pady=(10, 5), columnspan=2, sticky="nsew"
        )
        self.variable_child0_SN_filter = customtkinter.StringVar(value="")
        self.entry_child0_SN_filter = customtkinter.CTkEntry(
            self.frame_child0_SN_filter, textvariable=self.variable_child0_SN_filter
        )
        self.entry_child0_SN_filter.grid(row=0, column=0, padx=5, pady=5, sticky="nsew")
        self.btn_child0_filter_SN = customtkinter.CTkButton(
            self.frame_child0_SN_filter,
            image=self.filter_image,
            text="Filter SN",
            compound="left",
            command=lambda: self.button_onclick_event_filter_child_SN("Module Flex"),
            width=60,
        )
        self.btn_child0_filter_SN.grid(row=0, column=1, padx=5, pady=5)

        self._build_paged_combobox(
            self.frame_module_flex_child,
            key="MA-MF",
            command=self.combobox_MA_MF_event_select,
            legacy_attr="combobox_MA_MF_chi",
            row=7,
            column=0,
            padx=10,
            pady=10,
            sticky="nsew",
        )

        self.button_inspect_child_module_flex = customtkinter.CTkButton(
            self.frame_module_flex_child,
            text="INSPECT MODULE FLEX",
            command=self.button_inspect_child_module_flex_event_click,
        )
        self.button_inspect_child_module_flex.grid(row=8, column=0, padx=5, pady=5, columnspan=2)
        self.button_add_child_module_flex = customtkinter.CTkButton(
            self.frame_module_flex_child,
            text="CONNECT MODULE FLEX\nTO MODULE ABOVE",
            command=self.button_add_child_module_flex_event_click,
            fg_color=GUI_CONFIG.fg_active_color,
            hover_color=GUI_CONFIG.hover_active_color,
        )
        self.button_add_child_module_flex.grid(row=9, column=0, padx=5, pady=5, columnspan=2)
        self.button_delete_child_MF = customtkinter.CTkButton(
            self.frame_module_flex_child,
            text="DISCONNECT MODULE FLEX\nFROM ITS PARENT",
            command=self.button_delete_child_module_flex_event_click,
            state="disabled",
            fg_color=GUI_CONFIG.fg_color_standard_but_red,
            hover_color=GUI_CONFIG.hover_color_standard_but_red,
        )
        self.button_delete_child_MF.grid(row=10, column=0, padx=5, pady=5, columnspan=2)

        #
        # === Hybrid HV-side ===
        #
        self.frame_HY_HV_child = customtkinter.CTkFrame(self.frame_module_children)
        self.frame_HY_HV_child.grid(row=1, column=1, padx=5, pady=5, sticky="nsew")
        self.frame_HY_HV_child.grid_columnconfigure((0, 1), weight=1)
        self.label_HY_HV_child = customtkinter.CTkLabel(
            self.frame_HY_HV_child, text="Child Hybrid HV-side"
        )
        self.label_HY_HV_child.grid(row=0, column=0, padx=5, pady=(5, 0), columnspan=2)
        self.label_HY_HV_child_loc = customtkinter.CTkLabel(self.frame_HY_HV_child, text="Location")
        self.label_HY_HV_child_loc.grid(row=1, column=0, padx=5, pady=5, columnspan=2)
        self.combobox_MA_HY_HV_child_loc = customtkinter.CTkComboBox(
            self.frame_HY_HV_child,
            values=["All locations"],
            command=self.change_MA_child_HY_HV_filter_event,
            width=250,
        )
        self.combobox_MA_HY_HV_child_loc.grid(row=2, column=0, padx=5, pady=5, columnspan=2)
        self.combobox_MA_HY_HV_child_loc.set("All locations")
        self.label_HY_HV_child_conn = customtkinter.CTkLabel(
            self.frame_HY_HV_child, text="Connection status"
        )
        self.label_HY_HV_child_conn.grid(row=3, column=0, padx=5, pady=(5, 0), columnspan=2)
        self.optionmenu_MA_child_HY_HV_conn = customtkinter.CTkOptionMenu(
            self.frame_HY_HV_child,
            values=["Not yet connected children", "All children"],
            command=self.change_MA_child_HY_HV_filter_event,
            width=250,
        )
        self.optionmenu_MA_child_HY_HV_conn.grid(row=4, column=0, padx=5, pady=5, columnspan=2)
        self.optionmenu_MA_child_HY_HV_conn.set("All children")

        self.label_HY_HV_child_SN = customtkinter.CTkLabel(
            self.frame_HY_HV_child, text="HY HV-side SN"
        )
        self.label_HY_HV_child_SN.grid(row=7, column=0, padx=5, pady=(5, 0), columnspan=2)

        self.frame_child1_SN_filter = customtkinter.CTkFrame(self.frame_HY_HV_child)
        self.frame_child1_SN_filter.grid(
            row=8, column=0, padx=10, pady=(10, 5), columnspan=2, sticky="nsew"
        )
        self.variable_child1_SN_filter = customtkinter.StringVar(value="")
        self.entry_child1_SN_filter = customtkinter.CTkEntry(
            self.frame_child1_SN_filter, textvariable=self.variable_child1_SN_filter
        )
        self.entry_child1_SN_filter.grid(row=0, column=0, padx=5, pady=5, sticky="nsew")
        self.btn_child1_filter_SN = customtkinter.CTkButton(
            self.frame_child1_SN_filter,
            image=self.filter_image,
            text="Filter SN",
            compound="left",
            command=lambda: self.button_onclick_event_filter_child_SN("HY_HV"),
            width=60,
        )
        self.btn_child1_filter_SN.grid(row=0, column=1, padx=5, pady=5, columnspan=2)

        self._build_paged_combobox(
            self.frame_HY_HV_child,
            key="MA-Hybrid-HV",
            command=self.combobox_MA_HY_HV_event_select,
            legacy_attr="combobox_MA_HY_HV_chi",
            row=9,
            column=0,
            padx=10,
            pady=10,
            sticky="nsew",
        )

        self.button_inspect_child_HY_HV = customtkinter.CTkButton(
            self.frame_HY_HV_child,
            text="INSPECT HY HV-side",
            command=self.button_inspect_child_HY_HV_event_click,
        )
        self.button_inspect_child_HY_HV.grid(row=10, column=0, padx=5, pady=5, columnspan=2)
        self.button_add_child_HY_HV = customtkinter.CTkButton(
            self.frame_HY_HV_child,
            text="CONNECT HY HV-side\nTO MODULE ABOVE",
            command=self.button_add_child_HY_HV_event_click,
            fg_color=GUI_CONFIG.fg_active_color,
            hover_color=GUI_CONFIG.hover_active_color,
        )
        self.button_add_child_HY_HV.grid(row=11, column=0, padx=5, pady=5, columnspan=2)
        self.button_delete_child_HY_HV = customtkinter.CTkButton(
            self.frame_HY_HV_child,
            text="DISCONNECT HY HV-side\nFROM ITS PARENT",
            command=self.button_delete_child_HY_HV_event_click,
            state="disabled",
            fg_color=GUI_CONFIG.fg_color_standard_but_red,
            hover_color=GUI_CONFIG.hover_color_standard_but_red,
        )
        self.button_delete_child_HY_HV.grid(row=12, column=0, padx=5, pady=5, columnspan=2)

        #
        # === Hybrid LV-side ===
        #
        self.frame_HY_LV_child = customtkinter.CTkFrame(self.frame_module_children)
        self.frame_HY_LV_child.grid(row=1, column=2, padx=5, pady=5, sticky="nsew")
        self.frame_HY_LV_child.grid_columnconfigure((0, 1), weight=1)
        self.label_HY_LV_child = customtkinter.CTkLabel(
            self.frame_HY_LV_child, text="Child Hybrid LV-side"
        )
        self.label_HY_LV_child.grid(row=0, column=0, padx=5, pady=(5, 0), columnspan=2)
        self.label_HY_LV_child_loc = customtkinter.CTkLabel(self.frame_HY_LV_child, text="Location")
        self.label_HY_LV_child_loc.grid(row=1, column=0, padx=5, pady=(5, 0), columnspan=2)
        self.combobox_MA_HY_LV_child_loc = customtkinter.CTkComboBox(
            self.frame_HY_LV_child,
            values=["All locations"],
            command=self.change_MA_child_HY_LV_filter_event,
            width=250,
        )
        self.combobox_MA_HY_LV_child_loc.grid(row=2, column=0, padx=5, pady=5, columnspan=2)
        self.combobox_MA_HY_LV_child_loc.set("All locations")
        self.label_HY_LV_child_conn = customtkinter.CTkLabel(
            self.frame_HY_LV_child, text="Connection status"
        )
        self.label_HY_LV_child_conn.grid(row=3, column=0, padx=5, pady=(5, 0), columnspan=2)
        self.optionmenu_MA_child_HY_LV_conn = customtkinter.CTkOptionMenu(
            self.frame_HY_LV_child,
            values=["Not yet connected children", "All children"],
            command=self.change_MA_child_HY_LV_filter_event,
            width=250,
        )
        self.optionmenu_MA_child_HY_LV_conn.grid(row=4, column=0, padx=5, pady=5, columnspan=2)
        self.optionmenu_MA_child_HY_LV_conn.set("All children")

        self.label_HY_LV_child_SN = customtkinter.CTkLabel(
            self.frame_HY_LV_child, text="HY LV-side SN"
        )
        self.label_HY_LV_child_SN.grid(row=7, column=0, padx=5, pady=(5, 0), columnspan=2)

        self.frame_child2_SN_filter = customtkinter.CTkFrame(self.frame_HY_LV_child)
        self.frame_child2_SN_filter.grid(
            row=8, column=0, padx=10, pady=(10, 5), columnspan=2, sticky="nsew"
        )
        self.variable_child2_SN_filter = customtkinter.StringVar(value="")
        self.entry_child2_SN_filter = customtkinter.CTkEntry(
            self.frame_child2_SN_filter, textvariable=self.variable_child2_SN_filter
        )
        self.entry_child2_SN_filter.grid(row=0, column=0, padx=5, pady=5, sticky="nsew")
        self.btn_child2_filter_SN = customtkinter.CTkButton(
            self.frame_child2_SN_filter,
            image=self.filter_image,
            text="Filter SN",
            compound="left",
            command=lambda: self.button_onclick_event_filter_child_SN("HY_LV"),
            width=60,
        )
        self.btn_child2_filter_SN.grid(row=0, column=1, padx=5, pady=5, columnspan=2)

        self._build_paged_combobox(
            self.frame_HY_LV_child,
            key="MA-Hybrid-LV",
            command=self.combobox_MA_HY_LV_event_select,
            legacy_attr="combobox_MA_HY_LV_chi",
            row=9,
            column=0,
            padx=10,
            pady=10,
            sticky="nsew",
        )

        self.button_inspect_child_HY_LV = customtkinter.CTkButton(
            self.frame_HY_LV_child,
            text="INSPECT HY LV-side",
            command=self.button_inspect_child_HY_LV_event_click,
        )
        self.button_inspect_child_HY_LV.grid(row=10, column=0, padx=5, pady=5, columnspan=2)
        self.button_add_child_HY_LV = customtkinter.CTkButton(
            self.frame_HY_LV_child,
            text="CONNECT HY LV-side\nTO MODULE ABOVE",
            command=self.button_add_child_HY_LV_event_click,
            fg_color=GUI_CONFIG.fg_active_color,
            hover_color=GUI_CONFIG.hover_active_color,
        )
        self.button_add_child_HY_LV.grid(row=11, column=0, padx=5, pady=5, columnspan=2)
        self.button_delete_child_HY_LV = customtkinter.CTkButton(
            self.frame_HY_LV_child,
            text="DISCONNECT HY LV-side\nFROM ITS PARENT",
            command=self.button_delete_child_HY_LV_event_click,
            state="disabled",
            fg_color=GUI_CONFIG.fg_color_standard_but_red,
            hover_color=GUI_CONFIG.hover_color_standard_but_red,
        )
        self.button_delete_child_HY_LV.grid(row=12, column=0, padx=5, pady=5, columnspan=2)

        # ******************************************
        #
        # === Slot global/local for FT selection ===
        #
        # ******************************************

        self.frame_ft_rel = customtkinter.CTkFrame(self.frame_main, width=600)
        self.frame_ft_rel.grid(
            row=0, column=0, padx=5, pady=5, sticky="nsew", rowspan=2, columnspan=2
        )

        #
        # === 1st line ===
        #
        self.frame_slot_sel = customtkinter.CTkFrame(self.frame_ft_rel)
        self.frame_slot_sel.grid(row=0, column=0, padx=5, pady=5, sticky="nsew", columnspan=3)
        self.frame_slot_sel.grid_columnconfigure((0, 1, 2, 3, 4), weight=1)
        self.frame_slot_sel.grid_rowconfigure((0, 1, 2), weight=1)

        self.optionmenu_slot_vessel = customtkinter.CTkOptionMenu(
            self.frame_slot_sel,
            values=["Vessel: 1", "Vessel: 2", "Vessel: M", "Vessel: D"],
            command=self.change_slot_selection_event,
            width=200,
        )
        self.optionmenu_slot_vessel.grid(row=0, column=0, padx=5, pady=10)
        self.optionmenu_slot_vessel.set("Vessel: 1")

        self.optionmenu_slot_layer = customtkinter.CTkOptionMenu(
            self.frame_slot_sel,
            values=["Layer: 0", "Layer: 1", "Layer: 2", "Layer: 3"],
            command=self.change_slot_selection_event,
            width=200,
        )
        self.optionmenu_slot_layer.grid(row=1, column=0, padx=5, pady=10)
        self.optionmenu_slot_layer.set("Layer: 0")

        self.optionmenu_slot_quadrant = customtkinter.CTkOptionMenu(
            self.frame_slot_sel,
            values=["Quadrant: 0", "Quadrant: 1", "Quadrant: 2", "Quadrant: 3"],
            command=self.change_slot_selection_event,
            width=200,
        )
        self.optionmenu_slot_quadrant.grid(row=2, column=0, padx=5, pady=10)
        self.optionmenu_slot_quadrant.set("Quadrant: 0")

        self.label_slot_global = customtkinter.CTkLabel(
            self.frame_slot_sel, text="Global (type in):"
        )
        self.label_slot_global.grid(row=0, column=1, padx=10, pady=10, sticky="nsew")

        self.button_find_slot = customtkinter.CTkButton(
            self.frame_slot_sel,
            text="FIND IN SLOT TABLE",
            command=self.button_find_slot_event_click,
        )
        self.button_find_slot.grid(row=1, column=1, padx=10, pady=10, sticky="nsew")

        self.button_inspect_slot = customtkinter.CTkButton(
            self.frame_slot_sel,
            text="INSPECT SLOT",
            command=self.button_inspect_slot_event_click,
        )
        self.button_inspect_slot.grid(row=3, column=1, padx=10, pady=10)

        self.label_slot_local = customtkinter.CTkLabel(self.frame_slot_sel, text="Local (derived):")
        self.label_slot_local.grid(row=2, column=1, padx=10, pady=10, sticky="nsew")

        self.label_slot_DU_type = customtkinter.CTkLabel(self.frame_slot_sel, text="DU type")
        self.label_slot_DU_type.grid(row=1, column=2, padx=10, pady=10, sticky="nsew")

        self.slot_loc_DUtype_variable = customtkinter.StringVar(value="- automatic -")
        self.slot_loc_DUtype_entry = customtkinter.CTkEntry(
            self.frame_slot_sel,
            textvariable=self.slot_loc_DUtype_variable,
            state="disabled",
        )
        self.slot_loc_DUtype_entry.grid(row=2, column=2, padx=10, pady=10, sticky="nsew")

        self.slot_glob_row_variable = customtkinter.StringVar(value="")
        self.slot_glob_row_entry = customtkinter.CTkEntry(
            self.frame_slot_sel, textvariable=self.slot_glob_row_variable
        )
        self.slot_glob_row_entry.grid(row=0, column=3, padx=10, pady=10, sticky="nsew")

        self.label_slot_row = customtkinter.CTkLabel(self.frame_slot_sel, text="Row")
        self.label_slot_row.grid(row=1, column=3, padx=10, pady=10, sticky="nsew")

        self.slot_loc_row_variable = customtkinter.StringVar(value="- automatic -")
        self.slot_loc_row_entry = customtkinter.CTkEntry(
            self.frame_slot_sel,
            textvariable=self.slot_loc_row_variable,
            state="disabled",
        )
        self.slot_loc_row_entry.grid(row=2, column=3, padx=10, pady=10, sticky="nsew")

        self.slot_glob_mod_variable = customtkinter.StringVar(value="")
        self.slot_glob_mod_entry = customtkinter.CTkEntry(
            self.frame_slot_sel, textvariable=self.slot_glob_mod_variable
        )
        self.slot_glob_mod_entry.grid(row=0, column=4, padx=10, pady=10, sticky="nsew")

        self.label_slot_mod = customtkinter.CTkLabel(self.frame_slot_sel, text="Mod")
        self.label_slot_mod.grid(row=1, column=4, padx=10, pady=10, sticky="nsew")

        self.slot_loc_mod_variable = customtkinter.StringVar(value="- automatic -")
        self.slot_loc_mod_entry = customtkinter.CTkEntry(
            self.frame_slot_sel,
            textvariable=self.slot_loc_mod_variable,
            state="disabled",
        )
        self.slot_loc_mod_entry.grid(row=2, column=4, padx=10, pady=10, sticky="nsew")

        #
        # === 2nd line ===
        #
        self.label_ft_gen = customtkinter.CTkLabel(
            self.frame_ft_rel,
            text="Suitable FT batch(es)/meta-generation for this VLQ:",
        )
        self.label_ft_gen.grid(row=1, column=0, padx=10, pady=10, sticky="nsew")

        # demo V1 (PEB 1F): 20WFTC11F/20WFTS11F/20WFTG11F (old order cat 01--36), 20WFTG12F (new order cat 37--57)
        # Pre-production: 20WFTCP1F/20WFTSP1F/20WFTGP1F/20WFTMP1F (cat 01--62)
        # Main Production: 20WFTCM1F/20WFTSM1F/20WFTGM1F/20WFTMM1F (cat 01--62)
        self.label_ft_gen_output = customtkinter.CTkLabel(self.frame_ft_rel, text=" ")
        self.label_ft_gen_output.grid(row=1, column=1, padx=10, pady=10, sticky="nsew")

        #
        # === 3rd line ===
        #
        self.label_ft_type = customtkinter.CTkLabel(
            self.frame_ft_rel,
            text="Derived FT type of this FT generation for this Slot:",
        )
        self.label_ft_type.grid(row=2, column=0, padx=10, pady=10, sticky="nsew")

        self.label_ft_type_output = customtkinter.CTkLabel(self.frame_ft_rel, text=" ")
        self.label_ft_type_output.grid(row=2, column=1, padx=10, pady=10, sticky="nsew")

        #
        # === 4/5th line ===
        #
        self.label_combobox_ft = customtkinter.CTkLabel(
            self.frame_ft_rel, text="FTs matching selection criteria:"
        )
        self.label_combobox_ft.grid(row=4, column=0, padx=10, pady=10, sticky="nsew")

        self.frame_childFT_SN_filter = customtkinter.CTkFrame(self.frame_ft_rel)
        self.frame_childFT_SN_filter.grid(row=3, column=1, padx=10, pady=(10, 5), sticky="nsew")
        self.variable_childFT_SN_filter = customtkinter.StringVar(value="")
        self.entry_childFT_SN_filter = customtkinter.CTkEntry(
            self.frame_childFT_SN_filter, textvariable=self.variable_childFT_SN_filter
        )
        self.entry_childFT_SN_filter.grid(row=0, column=0, padx=5, pady=5, sticky="nsew")
        self.filter_image = customtkinter.CTkImage(
            load_image_from_assets("searchIcon.png"), size=(20, 20)
        )
        self.btn_childFT_filter_SN = customtkinter.CTkButton(
            self.frame_childFT_SN_filter,
            image=self.filter_image,
            text="Filter SN",
            compound="left",
            command=lambda: self.button_onclick_event_filter_child_SN("generic child"),
            width=60,
        )
        self.btn_childFT_filter_SN.grid(row=0, column=1, padx=5, pady=5)

        self.optionmenu_ft_conn = customtkinter.CTkOptionMenu(
            self.frame_ft_rel,
            values=["Not yet connected FTs", "All FTs"],
            command=self.change_ft_conn_event,
            width=250,
        )
        self.optionmenu_ft_conn.grid(row=4, column=0, padx=10, pady=10)
        self.optionmenu_ft_conn.set("All FTs")

        self._build_paged_combobox(
            self.frame_ft_rel,
            key="FT",
            command=self.combobox_ft_event_select,
            legacy_attr="combobox_ft",
            row=4,
            column=1,
        )

        self.button_inspect_ft = customtkinter.CTkButton(
            self.frame_ft_rel,
            text="INSPECT FT",
            command=self.button_inspect_ft_event_click,
        )
        self.button_inspect_ft.grid(row=4, column=2, padx=10, pady=10)

        self.button_delete_connected_ft = customtkinter.CTkButton(
            self.frame_ft_rel,
            text="DISCONNECT SELECTED FT",
            command=self.button_delete_connected_ft_event_click,
            state="disabled",
            fg_color=GUI_CONFIG.fg_color_standard_but_red,
            hover_color=GUI_CONFIG.hover_color_standard_but_red,
        )
        self.button_delete_connected_ft.grid(row=5, column=1, padx=10, pady=(10, 5))

        self.button_add_ft = customtkinter.CTkButton(
            self.frame_ft_rel,
            text="ADD PARTS TREE",
            command=self.button_add_ft_event_click,
        )
        self.button_add_ft.grid(row=5, column=2, padx=10, pady=10)

        # footer: info for user (e.g. Warning, Error)
        self.label_info = customtkinter.CTkLabel(
            self.frame_main,
            text=" ",
            font=customtkinter.CTkFont(size=16, weight="bold"),
        )
        self.label_info.grid(row=2, column=0, padx=10, pady=10, columnspan=2)

        # *************************************************
        #
        # === Filling variables with defaults / startup ===
        #
        # *************************************************

        self.api_status = 1
        # always a string: NO_USER before login, the CERN account after
        self.user = NO_USER
        self.users = [NO_USER, NEW_USER_PLACEHOLDER]
        self.slots = None
        self.manufacturers, self.locations = [], []
        self._write_in_progress = False
        self._init_state()
        self._ui_queue = queue.Queue()
        self._pump_ui_queue()

        print("=" * 80)
        print("Welcome to hgtd-tools!")
        print("-" * 80)
        self._check_version_against_upstream()

        try:
            self.slots = logic.load_slots()
            self.manufacturers, self.locations = logic.load_reference_data()
        except logic.ApiFailure as e:
            self._show_api_failure(e)
            return
        self._set_api_status(True)

        manufacturer_names = ["All manufacturers"] + [
            m["manufacturer_name"] for m in self.manufacturers
        ]
        location_names = ["All locations"] + [m["location_name"] for m in self.locations]
        self.combobox_child_manu.configure(values=manufacturer_names)
        self.combobox_MA_mod_par_manu.configure(values=manufacturer_names)
        for cb in (
            self.combobox_MA_mod_par_loc,
            self.combobox_MA_MF_child_loc,
            self.combobox_MA_HY_HV_child_loc,
            self.combobox_MA_HY_LV_child_loc,
        ):
            cb.configure(values=location_names)
        self.select_operation_mode_reload(GUI_CONFIG.default_operation_mode)

    # ------------------------------------------------------------------
    # Login
    # ------------------------------------------------------------------

    def authenticate_return_function(self, result, response):
        """Finalize login attempt, update UI"""
        ok = (
            str(response).startswith("20")
            and isinstance(result, str)
            and result.strip() != ""
            and result not in (NO_USER, NEW_USER_PLACEHOLDER)
        )
        self._set_api_status(ok)
        if not ok:
            self._show_error("New user could not be authenticated.", str(response))
            # do not keep a previous identity alive after a failed login
            self.user = NO_USER
            self.optionmenu_user.set(NO_USER)
            return

        self._clear_info()
        self.user = result
        old_users = self.users[:-1]  # all old ones without 'new...'
        if result not in old_users:
            self.users = old_users + [result, NEW_USER_PLACEHOLDER]
            self.optionmenu_user.configure(values=self.users)
        self.optionmenu_user.set(result)

    def authenticate_user(self):
        """Open a tiny window with extra inputs, return new_authenticated_user"""
        if self.user_window is None or not self.user_window.winfo_exists():
            self.user_window = LoginDialog(self.authenticate_return_function)
        else:
            self.user_window.focus()

    def change_user_event(self, selected_user: str):
        """Handle selection of user name, including new authentication."""
        if selected_user == NEW_USER_PLACEHOLDER:
            # Drop the previous identity *before* opening the dialog: the
            # dialog is asynchronous, so anything else would let a failed
            # or abandoned login write records under the old user.
            self.user = NO_USER
            self.authenticate_user()
        else:
            self.user = selected_user

    # ------------------------------------------------------------------
    # Snapshots of filter widgets (read on the Tk thread, used by workers)
    # ------------------------------------------------------------------

    @staticmethod
    def _value(widget):
        """Widget value, or None while it still shows a placeholder."""
        v = widget.get()
        return None if v in SELECTION_PLACEHOLDERS else v

    def _pc_filters(self):
        return logic.PCFilters(
            par_type=self._value(self.combobox_par_type),
            chi_type=self._value(self.combobox_chi_type),
            child_manu=self.combobox_child_manu.get(),
            child_conn=self.optionmenu_child_conn.get(),
            child_sn_filter=self.entry_child_SN_filter.get(),
        )

    def _ma_filters(self):
        return logic.MAFilters(
            branches={
                "Module": logic.MABranchFilter(
                    location=self.combobox_MA_mod_par_loc.get(),
                    manufacturer=self.combobox_MA_mod_par_manu.get(),
                    connection=self.optionmenu_MA_mod_par_conn.get(),
                    sn_filter=self.entry_module_parent_SN_filter.get() or "",
                ),
                "Module Flex": logic.MABranchFilter(
                    location=self.combobox_MA_MF_child_loc.get(),
                    connection=self.optionmenu_MA_child_MF_conn.get(),
                    sn_filter=self.entry_child0_SN_filter.get() or "",
                ),
                "HY_HV": logic.MABranchFilter(
                    location=self.combobox_MA_HY_HV_child_loc.get(),
                    connection=self.optionmenu_MA_child_HY_HV_conn.get(),
                    sn_filter=self.entry_child1_SN_filter.get() or "",
                ),
                "HY_LV": logic.MABranchFilter(
                    location=self.combobox_MA_HY_LV_child_loc.get(),
                    connection=self.optionmenu_MA_child_HY_LV_conn.get(),
                    sn_filter=self.entry_child2_SN_filter.get() or "",
                ),
            }
        )

    def _show_choices(self, key, choices):
        self._set_pagination(key, chunks=choices.chunks, n_pages=choices.n_pages)

    def _du_type(self):
        return self.du_state.du_type if self.du_state is not None else None

    # ------------------------------------------------------------------
    # Loading part lists
    # ------------------------------------------------------------------

    def _refresh_pc(self, which="both"):
        """ML/DA-DU/-PEB: reload parent and/or child choices."""
        mode = self.operation_mode
        parent_kind, child_kind = logic.PARENT_CHILD_KINDS[mode]
        filters = self._pc_filters()
        want_parent = which in ("both", "parent_only")
        want_child = which in ("both", "child_only")

        def work():
            result = {}
            if want_parent:
                result["parent"] = logic.fetch_parent_choices(parent_kind, child_kind, filters)
            if want_child:
                result["child"] = logic.fetch_child_choices(parent_kind, child_kind, filters)
            return result

        def done(result):
            if self.operation_mode != mode:
                return  # the user switched modes in the meantime
            if "parent" in result:
                self.parent_choices = result["parent"]
                self._show_choices("DA-par-SN", self.parent_choices)
                if mode == MODE_ML:
                    self.combobox_p_c_event_select(None)
            if "child" in result:
                self.child_choices = result["child"]
                self._show_choices("DA-chi-SN", self.child_choices)
                if mode in (MODE_ML, MODE_DU):
                    self.combobox_p_c_event_select(None)

        def failed():
            if self.operation_mode != mode:
                return
            if want_parent:
                self.parent_choices = logic.EMPTY_CHOICES
                self._show_choices("DA-par-SN", self.parent_choices)
            if want_child:
                self.child_choices = logic.EMPTY_CHOICES
                self._show_choices("DA-chi-SN", self.child_choices)

        self._run_task(work, done, on_error=failed)

    def _refresh_ft(self):
        """DA-FT: reload FTs matching the slot requirement and filters."""
        ft_filter = self.ft_filter
        sn_filter = self.entry_childFT_SN_filter.get()
        ft_conn = self.optionmenu_ft_conn.get()

        def done(choices):
            self.ft_choices = choices
            self._show_choices("FT", choices)

        self._run_task(lambda: logic.fetch_ft_choices(ft_filter, sn_filter, ft_conn), done)

    def _refresh_ma(self, update="all", done_msg=None):
        """MA: reload the requested branch(es); `done_msg` is shown afterwards."""
        filters = self._ma_filters()
        branches = logic.ma_branches(update)

        # warn BEFORE the slow query starts
        if logic.ma_query_is_slow(filters, update):
            self._show_warning(
                "You did not preselect any parts other than via their "
                "connection status,\nthis DB query can take a significant amount "
                "of time to finish.\n(Please consider quitting the application and "
                "build a new query, only using connection status as the last filter "
                "criterion.)"
            )
            self._pending_slow_warning = True
        else:
            self._clear_info()
            self._pending_slow_warning = False

        def reset_branch_state():
            if "Module" in branches:
                self.module_children = logic.ModuleChildren()
            for b in branches:
                if b in _MA_CHILD_UI:
                    self.ma_child_relations[b] = []
                    getattr(self, _MA_CHILD_UI[b][0]).configure(state="disabled")

        def done(choices):
            reset_branch_state()
            self._clear_info()
            if self._pending_slow_warning:
                self._show_info("Slow query finished.")
                self._pending_slow_warning = False
            for branch, c in choices.items():
                self.ma_choices[branch] = c
                self._show_choices(_MA_WIDGETS[branch][0], c)
            if done_msg:
                self._show_info(done_msg)

        def failed():
            self._pending_slow_warning = False
            reset_branch_state()
            for b in branches:
                self.ma_choices[b] = logic.EMPTY_CHOICES

        self._run_task(lambda: logic.fetch_ma_choices(filters, update), done, on_error=failed)

    # ------------------------------------------------------------------
    # Operation mode
    # ------------------------------------------------------------------

    # https://stackoverflow.com/a/23944658
    def select_operation_mode_reload(self, value):
        """Load part information and refresh UI of given operation mode."""
        self.operation_mode = value
        self._update_sidebar_operation_modes(value)
        self._reset_runtime_state()
        self._apply_layout()
        if value == MODE_MA:
            self._refresh_ma()
        elif value == MODE_ML:
            self._set_pagination(
                "DA-par-type",
                chunks=logic.DU_TYPES_CHUNKED,
                n_pages=len(logic.DU_TYPES_CHUNKED),
            )
            self.combobox_child_manu.grid()
            self._show_paged_combobox("DA-chi-type", visible=False)
            self.frame_clicked_position.grid()
            self.label_canvas.configure(text="Interactive canvas: accepting user click")
            self.label_combobox_parent_T.configure(text="Parent Part Type: Detector Unit")
            self.label_combobox_child_T.configure(text="Child Part Type: Module")
            self.label_position.configure(text="Position (derived from canvas interaction)")
            self.position_variable.set("- automatic -")
            self.position_entry.configure(state="disabled")
        elif value in (MODE_DU, MODE_PEB):
            chunks = logic.DU_TYPES_CHUNKED if value == MODE_DU else logic.PEB_TYPES_CHUNKED
            child_kind = logic.PARENT_CHILD_KINDS[value][1]
            self._show_paged_combobox("DA-par-type", visible=False)
            self.combobox_child_manu.grid_remove()
            self._set_pagination("DA-chi-type", chunks=chunks, n_pages=len(chunks))
            if value == MODE_DU:
                self.frame_clicked_position.grid()
            else:
                self.frame_clicked_position.grid_remove()
            self.label_canvas.configure(text="Static canvas: served from database")
            self.label_combobox_parent_T.configure(text="Parent Part Type: Detector")
            self.label_combobox_child_T.configure(text=f"Child Part Type: {child_kind}")
            self.label_position.configure(text="Position (type by hand)")
            self.position_variable.set("VxLyQz")
            self.position_entry.configure(state="normal")
        elif value == MODE_FT:
            self.optionmenu_slot_vessel.set("Vessel: 1")
            self.optionmenu_slot_layer.set("Layer: 0")
            self.optionmenu_slot_quadrant.set("Quadrant: 0")
            self.slot_loc_DUtype_variable.set("- automatic -")
            self.slot_loc_row_variable.set("- automatic -")
            self.slot_loc_mod_variable.set("- automatic -")
            self.slot_glob_row_variable.set("")
            self.slot_glob_mod_variable.set("")
            self._refresh_ft()

        if value in logic.PARENT_CHILD_KINDS:
            self.combobox_parent.set(PLACEHOLDER)
            self.combobox_child.set(PLACEHOLDER)
            self._refresh_pc("both")

    # ------------------------------------------------------------------
    # Module Assembly: writes
    # ------------------------------------------------------------------

    def button_add_child_module_flex_event_click(self):
        """MA: Connection of a MF to MO."""
        chi = self.combobox_MA_MF_chi.get()
        par = self.combobox_MA_mod_par.get()
        if not self._selected_non_placeholders(
            [chi, par], "Select a Module Flex & Module from the respective lists to proceed."
        ):
            return
        user = self._require_user()
        if user is None:
            return
        mf_id = self.ma_choices["Module Flex"].id_of(chi)
        module_id = self.ma_choices["Module"].id_of(par)
        self._run_write(
            lambda: logic.plan_add_module_flex(mf_id, module_id, user),
            on_done=lambda _plan: self._refresh_ma(
                "Module Flex", done_msg="Child Module Flex added successfully to ProdDB API."
            ),
        )

    def _add_child_hybrid(self, position):
        """MA: Connection of a HY to MO on the HV or LV side."""
        branch = f"HY_{position}"
        chi = getattr(self, _MA_WIDGETS[branch][1]).get()
        par = self.combobox_MA_mod_par.get()
        if not self._selected_non_placeholders(
            [chi, par],
            f"Select a HY {position}-side & Module from the respective lists to proceed.",
        ):
            return
        user = self._require_user()
        if user is None:
            return
        hybrid_id = self.ma_choices[branch].id_of(chi)
        module_id = self.ma_choices["Module"].id_of(par)
        self._run_write(
            lambda: logic.plan_add_hybrid(hybrid_id, module_id, position, user),
            on_done=lambda _plan: self._refresh_ma(
                branch, done_msg=f"Child {position}-side Hybrid added successfully to ProdDB API."
            ),
        )

    def button_add_child_HY_HV_event_click(self):
        """MA: Connection of a HY-HV to MO."""
        self._add_child_hybrid("HV")

    def button_add_child_HY_LV_event_click(self):
        """MA: Connection of a HY-LV to MO."""
        self._add_child_hybrid("LV")

    def _delete_parents(self, part_id, of_kind, error_msg, on_done):
        """Delete parent relations of one part (after a login check)."""
        if self._require_user() is None:
            return
        self._run_write(
            lambda: logic.plan_delete_parents(part_id, of_kind),
            on_done=lambda _plan: (self._clear_info(), on_done()),
            error_msg=error_msg,
        )

    def _delete_ma_child(self, branch):
        """Disconnect a MF / HY from its parent MO."""
        relations = self.ma_child_relations[branch]
        if not relations:
            return
        button_attr, label = _MA_CHILD_UI[branch]

        def done():
            self.ma_child_relations[branch] = []
            getattr(self, button_attr).configure(state="disabled")

        self._delete_parents(
            relations[0]["part"]["part_id"],
            "Module",
            f"Existing {label} relation could not be deleted "
            "(disconnected from module) with ProdDB API.",
            done,
        )

    def button_delete_child_module_flex_event_click(self):
        """Disconnect MF from its parent MO."""
        self._delete_ma_child("Module Flex")

    def button_delete_child_HY_HV_event_click(self):
        """Disconnect HY-HV from its parent MO."""
        self._delete_ma_child("HY_HV")

    def button_delete_child_HY_LV_event_click(self):
        """Disconnect HY-LV from its parent MO."""
        self._delete_ma_child("HY_LV")

    # ------------------------------------------------------------------
    # Module Assembly: selection and filters
    # ------------------------------------------------------------------

    def combobox_MA_mod_event_select(self, _value=None):
        """MA: show the children of the selected MO."""
        self.module_children = logic.ModuleChildren()
        sn = self.combobox_MA_mod_par.get()
        if sn == PLACEHOLDER:
            return
        part_id = self.ma_choices["Module"].id_of(sn)
        self._clear_info()

        def done(children):
            self.module_children = children
            if children.info_text:
                print(children.info_text)
                self.label_info.configure(text=children.info_text)

        self._run_task(lambda: logic.fetch_module_children(part_id), done)

    def _select_ma_child(self, branch):
        """MA: show the parent module of the selected MF / HY."""
        self.ma_child_relations[branch] = []
        sn = getattr(self, _MA_WIDGETS[branch][1]).get()
        if sn == PLACEHOLDER:
            return
        part_id = self.ma_choices[branch].id_of(sn)
        button_attr, label = _MA_CHILD_UI[branch]
        button = getattr(self, button_attr)
        self._clear_info()
        button.configure(state="disabled")
        context = f"{label} relations could not be loaded from ProdDB API."

        def done(relations):
            self.ma_child_relations[branch] = list(relations)
            for r in relations:
                self._show_info(
                    f"This {label} is already connected to a module: "
                    f"{r['part_parent']['serial_number']}."
                )
            if relations:
                button.configure(state="normal")

        self._run_task(lambda: logic.fetch_module_parent(part_id, context), done)

    def combobox_MA_MF_event_select(self, _value=None):
        self._select_ma_child("Module Flex")

    def combobox_MA_HY_HV_event_select(self, _value=None):
        self._select_ma_child("HY_HV")

    def combobox_MA_HY_LV_event_select(self, _value=None):
        self._select_ma_child("HY_LV")

    def change_MA_parent_Mod_filter_event(self, _value=None):
        """MA: Reload possible parent MO given their user selections."""
        self._refresh_ma("Module")

    def change_MA_child_MF_filter_event(self, _value=None):
        self._refresh_ma("Module Flex")

    def change_MA_child_HY_HV_filter_event(self, _value=None):
        self._refresh_ma("HY_HV")

    def change_MA_child_HY_LV_filter_event(self, _value=None):
        self._refresh_ma("HY_LV")

    # ------------------------------------------------------------------
    # Module Loading / Detector Assembly DU / PEB
    # ------------------------------------------------------------------

    def button_add_event_click(self):
        """ML/DA-DU/-PEB: Connection of a child to parent at a position."""
        chi = self.combobox_child.get()
        par = self.combobox_parent.get()
        pos = self.position_entry.get()
        if not self._selected_non_placeholders(
            [chi, par, pos],
            "Select a child & parent from the respective lists and a position to proceed.",
        ):
            return
        user = self._require_user()
        if user is None:
            return
        chi_id = self.child_choices.id_of(chi)
        par_id = self.parent_choices.id_of(par)
        mode = self.operation_mode

        if mode == MODE_ML:

            def module_loaded(_plan):
                self.du_state = None
                self._load_du(chi, par)

            self._run_write(
                lambda: logic.plan_load_module(chi_id, par_id, pos, user),
                on_done=module_loaded,
            )
        elif mode == MODE_DU:
            du_type = self._du_type()
            slots = self.slots

            def du_placed(plan):
                self.canvas.itemconfig(self.duAlreadyPlacedText, text=f"Now placed at:\n{pos}")
                self._rewire_slots(plan.rewire_vlq, user)

            self._run_write(
                lambda: logic.plan_place_du(chi_id, par_id, pos, du_type, user, slots),
                on_done=du_placed,
            )
        elif mode == MODE_PEB:
            peb_type = self.peb_type
            self._run_write(lambda: logic.plan_place_peb(chi_id, par_id, pos, peb_type, user))

    def _rewire_slots(self, vlq, user):
        """After placing a DU: connect its modules to the slots at the new position."""
        if self.du_state is None or not self.du_state.du_module_relations:
            return
        relations = list(self.du_state.du_module_relations)
        du_type = self.du_state.du_type
        slots = self.slots
        self._run_write(
            lambda: logic.plan_slot_rewiring(relations, slots, vlq, du_type, user),
            error_msg="Parent / Child relation could not be patched to ProdDB API.",
        )

    def button_delete_clicked_event_click(self):
        """Deletes all parents (any kind) of the clicked MO, reload UI."""
        if not self.clicked_module:
            return
        self._delete_parents(
            self.clicked_module["part"]["part_id"],
            "all",
            "Existing module relation could not be deleted (unloaded) with ProdDB API.",
            lambda: self.combobox_p_c_event_select(None),
        )

    def combobox_p_c_event_select(self, _value=None):
        """ML/DA-DU/-PEB: Refresh selected part info and UI."""
        self.du_state = None
        self.peb_type = None
        self._reset_clicked_module()
        self.canvas.delete("all")
        parent_sn = self.combobox_parent.get()
        child_sn = self.combobox_child.get()
        if self.operation_mode == MODE_ML and parent_sn != PLACEHOLDER:
            self._load_du(child_sn, parent_sn)
        elif self.operation_mode == MODE_DU and child_sn != PLACEHOLDER:
            self._load_du(child_sn, parent_sn)
        elif self.operation_mode == MODE_PEB and child_sn != PLACEHOLDER:
            self._load_peb(child_sn)

    def _load_du(self, child_sn, parent_sn):
        """Fetch the DU (and in ML the module to load) and draw it."""
        mode = self.operation_mode
        if mode == MODE_ML:
            du_sn = parent_sn
            du_id = self.parent_choices.id_of(du_sn)
            module_id = self.child_choices.id_of(child_sn) if child_sn != PLACEHOLDER else None
        else:
            du_sn = child_sn
            du_id = self.child_choices.id_of(du_sn)
            module_id = None

        def done(state):
            if self.operation_mode != mode:
                return
            self.du_state = state
            self._draw_du(du_sn)

        self._run_task(lambda: logic.fetch_du_state(du_sn, du_id, module_id), done)

    def _draw_du(self, du_sn):
        """Draw self.du_state on the canvas."""
        self.canvas.delete("all")
        self.duAlreadyPlacedText = self.canvas.create_text(
            380, 525, text="", anchor="nw", fill=GUI_CONFIG.fillColor_SU_Text
        )
        state = self.du_state
        if state is None or state.du_type is None:
            self._show_warning("Detector Unit type could not be retrieved from DU SN.")
            return
        self._clear_info()
        text_color = GUI_CONFIG.fillColor_SU_Text
        self.canvas.create_rectangle(40, 40, 360, 540, fill=GUI_CONFIG.fillColor_SU)
        used = state.used_positions
        for slot in state.slots:
            self._redraw_slot(slot, occupied=str(slot["slot"]) in used, under_mouse=False)
        self.canvas.create_text(
            140, 475, text=state.du_type, anchor="nw", font=("Arial", 50), fill=text_color
        )
        self.canvas.create_text(145, 20, text="Connector side", anchor="nw", fill=text_color)
        self.canvas.create_text(145, 545, text="Capacitor side", anchor="nw", fill=text_color)
        if "FI10" in du_sn:
            self.canvas.create_text(
                360, 290, text="Connector side", anchor="nw", fill=text_color, angle=90
            )
            self.canvas.create_text(
                20, 290, text="Capacitor side", anchor="nw", fill=text_color, angle=90
            )
        if state.fully_loaded:
            self.canvas.create_text(380, 475, text="Fully loaded DU", anchor="nw", fill=text_color)
        for r in state.detector_placements:
            # this DU was already placed somewhere in the detector
            self.duAlreadyPlacedText = self.canvas.create_text(
                380,
                525,
                text=f"Already placed at:\n{r['position']}",
                anchor="nw",
                fill=text_color,
            )

    def _load_peb(self, child_sn):
        peb_id = self.child_choices.id_of(child_sn)
        self._clear_info()

        def done(result):
            peb_type, placements = result
            if peb_type is None:
                self._show_warning("PEB type could not be retrieved from PEB SN.")
                return
            self.peb_type = peb_type
            for r in placements:
                self._show_info(
                    f"This PEB is already mounted to the parent detector, at {r['position']}."
                )

        self._run_task(lambda: logic.fetch_peb_state(child_sn, peb_id), done)

    def button_onclick_event_filter_child_SN(self, childIdentifier="Module Flex"):
        """Load possible parts after hitting child SN filter."""
        if self.operation_mode == MODE_MA:
            getattr(self, _MA_WIDGETS[childIdentifier][1]).set(PLACEHOLDER)
            self._refresh_ma(childIdentifier)
        elif self.operation_mode == MODE_FT:
            self.combobox_ft.set(PLACEHOLDER)
            self._refresh_ft()
        else:
            self.combobox_child.set(PLACEHOLDER)
            self._refresh_pc("child_only")

    def button_onclick_event_filter_parent_SN(self, parentIdentifier="Module"):
        """Load possible parts after hitting parent SN filter."""
        if self.operation_mode == MODE_MA:
            self.combobox_MA_mod_par.set(PLACEHOLDER)
            self._refresh_ma(parentIdentifier)

    def change_child_conn_event(self, _value=None):
        """ML/DA-DU/-PEB: Reload possible children given their connectivity status."""
        self.combobox_child.set(PLACEHOLDER)
        self._refresh_pc("child_only")

    def combobox_child_manu_event(self, _value=None):
        """ML: Reload possible children given their manufacturer."""
        self.combobox_child.set(PLACEHOLDER)
        self._refresh_pc("child_only")

    def combobox_par_type_event_select(self, _value=None):
        """ML: Refresh possible parents given the selected DU type."""
        self.combobox_parent.set(PLACEHOLDER)
        self._refresh_pc("parent_only")

    def combobox_chi_type_event_select(self, _value=None):
        """DA-DU/-PEB: Refresh possible children given the selected DU / PEB type."""
        self.combobox_child.set(PLACEHOLDER)
        if self.operation_mode in (MODE_DU, MODE_PEB):
            self._refresh_pc("child_only")

    # ------------------------------------------------------------------
    # Detector Assembly FT
    # ------------------------------------------------------------------

    def button_find_slot_event_click(self):
        """Find slot & load possible matching FTs given the filter."""
        self._clear_info()
        vessel = self.optionmenu_slot_vessel.get()[-1]
        self.ft_filter = ""
        self.combined_slot = logic.combined_slot_sn(
            vessel,
            self.optionmenu_slot_layer.get()[-1],
            self.optionmenu_slot_quadrant.get()[-1],
            self.slot_glob_row_entry.get(),
            self.slot_glob_mod_entry.get(),
        )
        self.ft_slot_relations = []
        self.ft_choices = logic.EMPTY_CHOICES
        self.combobox_ft.configure(values=[])
        self.combobox_ft.set(PLACEHOLDER)

        slot = logic.find_slot(self.slots, self.combined_slot)
        if slot is None:
            self._show_error(
                "Your combination of Vessel, Layer, Quadrant, Global Row & Module "
                "does not exist in the slot table."
            )
            return
        self.slot_loc_DUtype_variable.set(slot["SU_type"])
        self.slot_loc_row_variable.set(slot["SU_Row"])
        self.slot_loc_mod_variable.set(slot["SU_Module"])
        req = logic.ft_requirement_for_slot(slot, vessel)
        if req.generation_label is not None:
            self.label_ft_gen_output.configure(text=req.generation_label)
            self.ft_filter = req.ft_filter
        self.label_ft_type_output.configure(text=req.type_label)
        self._refresh_ft()

    def button_add_ft_event_click(self):
        """DA-FT: Connection of a FT to Slot."""
        chi = self.combobox_ft.get()
        par = self.combined_slot
        if not self._selected_non_placeholders(
            [chi, par], "Select a FT & Slot from the respective lists to proceed."
        ):
            return
        user = self._require_user()
        if user is None:
            return
        slot = logic.find_slot(self.slots, par)
        if slot is None:
            self._show_error(
                f"Slot {par} was not found in the slot table. Nothing was written to ProdDB API."
            )
            return
        ft_id = self.ft_choices.id_of(chi)
        ft_filter = self.ft_filter

        def ft_added(_plan):
            self.combobox_ft.set(PLACEHOLDER)
            self.ft_slot_relations = []
            self._refresh_ft()

        self._run_write(
            lambda: logic.plan_add_ft(chi, ft_id, slot, ft_filter, user),
            on_done=ft_added,
            success_msg=f"FT {chi} connected to slot {par} in ProdDB API.",
        )

    def button_delete_connected_ft_event_click(self):
        """Deletes all parents (any kind) of the selected FT."""
        if not self.ft_slot_relations:
            return

        def done():
            self.ft_slot_relations = []
            self.button_delete_connected_ft.configure(state="disabled")

        self._delete_parents(
            self.ft_slot_relations[0]["part"]["part_id"],
            "all",
            "Existing FT relation could not be deleted (disconnected from slot) with ProdDB API.",
            done,
        )

    def combobox_ft_event_select(self, _value=None):
        """DA-FT: show the slot the selected FT is connected to."""
        self.ft_slot_relations = []
        sn = self.combobox_ft.get()
        if sn == PLACEHOLDER:
            return
        ft_id = self.ft_choices.id_of(sn)
        self._clear_info()
        self.button_delete_connected_ft.configure(state="disabled")

        def done(relations):
            self.ft_slot_relations = list(relations)
            for r in relations:
                self._show_info(
                    f"This FT is already connected to a slot: {r['part_parent']['serial_number']}."
                )
            if relations:
                self.button_delete_connected_ft.configure(state="normal")

        self._run_task(lambda: logic.fetch_ft_slot_relations(ft_id), done)

    def change_ft_conn_event(self, _value=None):
        """Reload possible FTs given their connectivity status."""
        self._refresh_ft()

    def change_slot_selection_event(self, _value=None):
        """DA-FT: the slot menus only feed button_find_slot_event_click."""
        self.combined_slot = ""
        self.combobox_ft.set(PLACEHOLDER)

    # ------------------------------------------------------------------
    # Pagination
    # ------------------------------------------------------------------

    def button_combobox_paginationButton_click(self, key: str, direction: str):
        """Advance the paginated combobox identified by `key` by one page."""
        state = self.paged_comboboxes[key]
        shown = state["shown_page"]
        n_pages = state["n_pages"]

        if n_pages > 0:
            if direction == "L":
                shown = max(shown - 1, 1)
            elif direction == "R":
                shown = min(shown + 1, n_pages)
            else:
                raise NotImplementedError("Can only go left (L) or right (R) in pagination frame!")
        else:
            shown = 0

        state["shown_page"] = shown
        state["page_label"].configure(text=f"page {shown}/{n_pages}")

        cb = state["combobox"]
        if n_pages > 0:
            cb.configure(values=state["chunks"][shown - 1])
        else:
            cb.configure(values=[])
            cb.set(PLACEHOLDER)

    # ------------------------------------------------------------------
    # Inspect buttons (open the part page in the browser)
    # ------------------------------------------------------------------

    @staticmethod
    def _open_part(part_id):
        util.open_webbrowser_with_url(f"/viewparts/{part_id}")

    def _inspect(self, combobox, choices):
        sn = combobox.get()
        if sn != PLACEHOLDER:
            self._open_part(choices.id_of(sn))

    def button_inspect_child_event_click(self):
        self._inspect(self.combobox_child, self.child_choices)

    def button_inspect_parent_event_click(self):
        self._inspect(self.combobox_parent, self.parent_choices)

    def button_inspect_ft_event_click(self):
        self._inspect(self.combobox_ft, self.ft_choices)

    def button_inspect_parent_module_event_click(self):
        self._inspect(self.combobox_MA_mod_par, self.ma_choices["Module"])

    def button_inspect_child_module_flex_event_click(self):
        self._inspect(self.combobox_MA_MF_chi, self.ma_choices["Module Flex"])

    def button_inspect_child_HY_HV_event_click(self):
        self._inspect(self.combobox_MA_HY_HV_chi, self.ma_choices["HY_HV"])

    def button_inspect_child_HY_LV_event_click(self):
        self._inspect(self.combobox_MA_HY_LV_chi, self.ma_choices["HY_LV"])

    def button_inspect_clicked_event_click(self):
        if self.clicked_module:
            self._open_part(self.clicked_module["part"]["part_id"])

    def button_inspect_slot_event_click(self):
        slot = logic.find_slot(self.slots, self.combined_slot) if self.combined_slot else None
        if slot is None:
            self._show_error(
                "You first need to find the slot in the slot table to inspect its properties."
            )
            return
        self._clear_info()
        self._open_part(slot["part_id"])

    # ------------------------------------------------------------------
    # Canvas
    # ------------------------------------------------------------------

    def canvas_event_click(self, event):
        """Dispatch user click into canvas (ML or DA-DU)."""
        self._reset_clicked_module()
        state = self.du_state
        if state is None or state.du_type is None:
            return
        if self.operation_mode == MODE_ML:
            mouse_in_slot, occupied, slot = self._handle_canvas_click(event, state)
            position, warning = logic.evaluate_module_loading_click(
                module_has_parent=bool(state.module_relations_DU or state.module_relations_SLOT),
                mouse_in_slot=mouse_in_slot,
                slot_occupied=occupied,
                slot=slot,
            )
            if warning:
                self.position_variable.set("- automatic -")
                self._show_warning(warning)
            else:
                self.position_variable.set(position)
                self._clear_info()
        elif self.operation_mode == MODE_DU:
            self._handle_canvas_click(event, state, active_on_hover=False)

    def _handle_canvas_click(self, event, state, *, active_on_hover=True):
        """Hit-test a canvas click and update slot visuals + clicked-module state.

        `active_on_hover` repaints a free slot under the mouse ("you can drop
        here"); Detector Assembly DU suppresses it because clicks only matter
        for already-loaded modules there.

        Returns (mouse_in_slot, occupied, slot_name).
        """
        x = self.canvas.canvasx(event.x)
        y = self.canvas.canvasy(event.y)
        used = state.used_positions
        mouse_in_slot, occupied, slot_name = False, False, None
        for slot in state.slots:
            under_mouse = logic.point_in_rect(slot, x, y)
            is_occupied = str(slot["slot"]) in used
            self._redraw_slot(
                slot, occupied=is_occupied, under_mouse=under_mouse and active_on_hover
            )
            if under_mouse:
                mouse_in_slot = True
                slot_name = slot["slot"]
                if is_occupied:
                    relation = state.du_module_relations[used.index(str(slot["slot"]))]
                    self._activate_clicked_module(relation, slot)
                    occupied = True
        return mouse_in_slot, occupied, slot_name

    # https://stackoverflow.com/a/44100075
    def _canvas_place_rounded_rectangle(self, x1, y1, width_rect, height, radius=25, **kwargs):
        """Draw a rounded rectangle on canvas, passing its geo & style as arguments."""
        x2 = x1 + width_rect
        y2 = y1 + height

        points = [
            x1 + radius,
            y1,
            x1 + radius,
            y1,
            x2 - radius,
            y1,
            x2 - radius,
            y1,
            x2,
            y1,
            x2,
            y1 + radius,
            x2,
            y1 + radius,
            x2,
            y2 - radius,
            x2,
            y2 - radius,
            x2,
            y2,
            x2 - radius,
            y2,
            x2 - radius,
            y2,
            x1 + radius,
            y2,
            x1 + radius,
            y2,
            x1,
            y2,
            x1,
            y2 - radius,
            x1,
            y2 - radius,
            x1,
            y1 + radius,
            x1,
            y1 + radius,
            x1,
            y1,
        ]

        self.canvas.create_polygon(points, **kwargs, smooth=True)

    def _redraw_slot(self, slot, *, occupied, under_mouse):
        """Render one DU slot given its (occupied, under_mouse, interlock) state."""
        interlock = self.du_state.interlock_slots if self.du_state is not None else []
        is_interlock = str(slot["slot"]) in interlock
        if occupied:
            fill = GUI_CONFIG.fillColor_AlreadyLoadedSlot
        elif under_mouse:
            fill = GUI_CONFIG.fillColor_ActiveSlot
        elif is_interlock:
            fill = GUI_CONFIG.fillColor_InterlockSlot
        else:
            fill = GUI_CONFIG.fillColor_Slot
        kwargs = {"fill": fill}
        if (occupied or under_mouse) and is_interlock:
            kwargs["outline"] = GUI_CONFIG.fillColor_InterlockSlot
            kwargs["width"] = 10
        self._canvas_place_rounded_rectangle(slot["x"], slot["y"], slot["w"], slot["h"], **kwargs)

    def _activate_clicked_module(self, relation, slot):
        """Store the clicked module relation and enable inspect/unload buttons."""
        self.clicked_module = relation
        label = f"\n{relation['part']['serial_number']}\n at {slot['slot']}"
        self.button_inspect_clicked.configure(text=f"INSPECT CLICKED MODULE{label}", state="normal")
        self.button_delete_clicked.configure(text=f"UNLOAD CLICKED MODULE{label}", state="normal")

    def _reset_clicked_module(self):
        """Clear clicked-module state and disable inspect/unload buttons."""
        self.clicked_module = None
        self.button_inspect_clicked.configure(text="INSPECT CLICKED MODULE", state="disabled")
        self.button_delete_clicked.configure(text="UNLOAD CLICKED MODULE", state="disabled")

    # ------------------------------------------------------------------
    # Window
    # ------------------------------------------------------------------

    def change_appearance_mode_event(self, new_appearance_mode: str):
        """Change appearance mode (into: new_appearance_mode)."""
        customtkinter.set_appearance_mode(new_appearance_mode)

    def change_scaling_event(self, new_scaling: str):
        """Change UI scaling (into: new_scaling)."""
        customtkinter.set_widget_scaling(int(new_scaling.replace("%", "")) / 100)
        # widget scaling affects grid geometry, so re-apply the current mode's layout
        self._apply_layout()

    def help(self):
        """Create help window if it's None or destroyed, focus it."""
        if self.help_window is None or not self.help_window.winfo_exists():
            self.help_window = ToplevelWindow(self)
        else:
            self.help_window.focus()

    def exit(self):
        """Closes the GUI application."""
        self.destroy()

    def destroy(self):
        pump_id = getattr(self, "_pump_after_id", None)
        if pump_id is not None:
            self.after_cancel(pump_id)
            self._pump_after_id = None
        super().destroy()


def run_gui():
    """Starts the GUI application in main thread."""
    app = App()
    app.mainloop()


if __name__ == "__main__":
    run_gui()
