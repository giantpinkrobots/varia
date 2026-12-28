variaVersion = "dev" # Also update actions-inno-install-script.iss

import ctypes
import shutil
import gi
import sys
import json
import os
import threading
import subprocess
from urllib.parse import urlparse, parse_qs
from operator import itemgetter
import stringstorage
import atexit
import signal
import traceback
import struct
import libtorrent as lt

from download.actionrow import on_download_clicked
from download.listen import deal_with_simultaneous_download_limit, listen_to_aria2
from download.communicate import set_speed_limit, set_aria2c_download_directory, set_aria2c_custom_global_option, set_aria2c_cookies, set_lt_seeding, set_lt_encryption
from download.scheduler import schedule_downloads
from download.manage_downloads import pause_all, stop_all, check_all_status, total_download_speed_get
from download.aria2_instance import Aria2Instance
from download.torrents import add_torrent_file, show_torrent_not_enabled_error

from window.sidebar import window_create_sidebar
from window.content import window_create_content
from window.updater import windows_updater
from window.drag_and_drop import on_drag_enter, on_drag_leave, on_file_drop
from window.window_management import on_window_resize, apply_window_resize, save_window_size, update_mac_title_buttons

from tray.start_tray_process import start_tray_process
from initiate import initiate
from notification_handler import show_notification

global start_varia_server
global send_to_varia_instance
from server import start_varia_server, send_to_varia_instance, set_myapp

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk, Adw, GLib, Gio, Gdk

class MainWindowBase:
    window_create_sidebar = window_create_sidebar
    window_create_content = window_create_content
    windows_updater = windows_updater
    on_drag_enter = on_drag_enter
    on_drag_leave = on_drag_leave
    on_file_drop = on_file_drop
    on_window_resize = on_window_resize
    apply_window_resize = apply_window_resize
    save_window_size = save_window_size
    update_mac_title_buttons = update_mac_title_buttons

    set_speed_limit = set_speed_limit
    set_aria2c_download_directory = set_aria2c_download_directory
    set_aria2c_custom_global_option = set_aria2c_custom_global_option
    set_aria2c_cookies = set_aria2c_cookies
    listen_to_aria2 = listen_to_aria2
    schedule_downloads = schedule_downloads
    pause_all = pause_all
    stop_all = stop_all
    check_all_status = check_all_status
    total_download_speed_get = total_download_speed_get

    start_tray_process = start_tray_process

    initiate = initiate
    set_lt_seeding = set_lt_seeding
    set_lt_encryption = set_lt_encryption

    global tray_process_global

    def __init__(self, variaapp, appdir, appconf, first_run, aria2cexec, ffmpegexec, sevenzexec, jsruntimeexec, issnap, pkgdatadir, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.scheduler_currently_downloading = False
        self.appdir = appdir
        self.appconf = appconf
        self.bindir = aria2cexec[:-6]
        self.aria2cexec = aria2cexec
        self.remote_successful = False
        self.update_executable = None
        self.ffmpegexec = ffmpegexec
        self.tray_connection_thread_stop = False
        self.tray_process = None
        self.ip_geolocation_cache = {}
        self.preferences_shown = False
        self.issnap = issnap
        self.sevenzexec = sevenzexec
        self.jsruntimeexec = jsruntimeexec
        self.use_ssd = use_ssd
        self.pkgdatadir = pkgdatadir

        # Start aria2c process:
        self.aria2_instance = Aria2Instance(appconf, aria2cexec, appdir)

        if self.appconf['remote'] == '0' and self.aria2_instance.send_rpc_request("aria2.getVersion") == -1: # If we're not in remote mode and aria2c is not running
            self.aria2_instance.start_subprocess()

            # Ensure the aria2c process is running before continuing (timeout at 15 seconds):
            aria2_is_running = self.aria2_instance.ensure_aria2_running(15)

            if aria2_is_running == -1:
                print("Error: aria2c didn't start within 15 seconds.")
                sys.exit()

        # Start libtorrent session:
        self.ltsession = lt.session({
            "listen_interfaces": "0.0.0.0:6881",
        })

        set_lt_seeding(self) # We set this again after adding the downloads
        set_lt_encryption(self)

        # For 7-zip integration:
        self.supported_archive_formats = ["7z", "xz", "bzip2", "gzip", "tar", "zip", "wim", "apfs", "ar", "arj", "cab", "chm", "cpio", "cramfs", "dmg", "ext", "fat", "gpt", "hfs", "ihex", "iso", "lzh", "lzma", "mbr", "msi", "nsis", "ntfs", "qcow2", "rar", "rpm", "squashfs", "udf", "uefi", "vdi", "vhd", "vhdx", "vmdk", "xar", "z"]

        # Set up variables and all:
        aria2_connection_successful = initiate(self, variaapp, variaVersion, first_run, issnap)

        if aria2_connection_successful == -1:
            return

        self.super_secret_key_combo_held_keys = set()
        self.super_secret_key_combo_timer = None

        super_secret_key_controller = Gtk.EventControllerKey()
        super_secret_key_controller.connect("key-pressed", self.super_secret_key_combo_key_pressed)
        super_secret_key_controller.connect("key-released", self.super_secret_key_combo_key_released)
        self.add_controller(super_secret_key_controller)

        self.gtk_css_prover = None

        if self.appconf["use_kde_css"] == '1':
            self.gtk_load_css(css="kde_css")

        # Create window contents:
        window_create_sidebar(self, variaapp, variaVersion)
        window_create_content(self)

        if self.appconf["schedule_enabled"] == 1:
            try:
                self.sidebar_content_box.remove(self.sidebar_scheduler_label)
            except:
                pass
            self.sidebar_content_box.append(self.sidebar_scheduler_label)

        # Set download speed limit from appconf:
        if ((self.appconf["download_speed_limit_enabled"] == "1") and (self.appconf["download_speed_limit"][:-1] != "0")):
            set_speed_limit(self, self.appconf["download_speed_limit"])

        # Set download speed limit from appconf:
        if ((self.appconf["download_speed_limit_enabled"] == "1") and (self.appconf["download_speed_limit"][:-1] != "0")):
            set_speed_limit(self, self.appconf["download_speed_limit"])

        # Set download directory from appconf:
        set_aria2c_download_directory(self)

        # Set the maximum simultaneous download amount from appconf:
        set_aria2c_custom_global_option(self, "max-concurrent-downloads", str(self.appconf["download_simultaneous_amount"]))

        # Set the download segments:
        set_aria2c_custom_global_option(self, "split", str(self.appconf["download_segments"]))

        # Start checking for simultaneous download amount limit:
        thread = threading.Thread(target=lambda: deal_with_simultaneous_download_limit(self), daemon=True)
        thread.start()

        # Set the remote time setting:
        if self.appconf["remote_time"] == "1":
            set_aria2c_custom_global_option(self, "remote-time", "true")
        else:
            set_aria2c_custom_global_option(self, "remote-time", "false")

        # Set cookies.txt:
        set_aria2c_cookies(self)

        # Listen to aria2c:
        thread = threading.Thread(target=lambda: listen_to_aria2(self, variaapp), daemon=True)
        thread.start()

        # Begin the scheduler:
        thread = threading.Thread(target=lambda: schedule_downloads(self, True), daemon=True)
        thread.start()

        # Begin thread to show total download speed:
        self.total_download_speed_calculator_thread = threading.Thread(target=self.total_download_speed_get, args=(self.downloads, self.total_download_speed_label), daemon=True)
        self.total_download_speed_calculator_thread.start()

        # Add icon directories:
        icon_theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())

        if (os.name == 'nt' or os.uname().sysname == 'Darwin'):
            icon_theme.add_search_path("./icons")
        elif pkgdatadir:
            icon_theme.add_search_path(os.path.join(pkgdatadir, "..", "icons", "apps"))
            icon_theme.add_search_path(os.path.join(pkgdatadir, "..", "icons", "actions"))

        # Use server side decorations on Windows because tiling doesn't work well otherwise:
        if self.use_ssd:
            os.environ['GTK_CSD'] = '0'

        # Updater for Windows and Mac:
        if (os.name == 'nt' or os.uname().sysname == 'Darwin') and self.appconf["check_for_updates_on_startup_enabled"] == '1' and os.path.exists("./updater-function-enabled"):
            windows_updater(None, self, variaapp, None, variaVersion, 0)

        # Load incomplete downloads:
        default_state = {"url": None, "filename": None, "type": "regular", "video_options": {}, "paused": False, "index": 0, "dir": self.appconf["download_directory"], "percentage": 0, "gid": None}
        download_dicts = []

        save_files = []

        def build_save_files_list(dir):
            for item in os.scandir(dir):
                if item.is_file():
                    save_files.append(item.path)

        build_save_files_list(self.appconf["download_directory"])
        build_save_files_list(self.appdir)

        for file in save_files:
            if (file.endswith('.varia.json')) or (file.endswith('.varia')):
                if (file.endswith(".varia.json")):
                    current_filename = file.replace(".json", "")
                    os.rename(file, current_filename)
                else:
                    current_filename = file

                with open(current_filename, 'r') as f:
                    loaded_state = json.load(f)
                    state = {**default_state, **loaded_state}

                    # Skip videos if in remote mode:
                    if self.remote_successful == True and state["video_options"] != {}:
                        continue

                    download_dicts.append(state)

                os.remove(current_filename)

        download_dicts = sorted(download_dicts, key=itemgetter("index"))

        for download in download_dicts:
            on_download_clicked(None, self, download["url"], download["filename"], None, download["type"], download["video_options"], download["paused"], download["dir"], download["percentage"], download["gid"], None)

        self.check_all_status() # Set Pause All / Resume All button

        set_lt_seeding(self) # Set it again to make sure after adding downloads

        self.connect('close-request', self.exit_or_tray, variaapp)
        self.connect("notify::default-width", self.on_window_resize)
        self.connect("notify::maximized", self.on_window_resize)
        GLib.timeout_add(100, self.on_window_resize, None, None)

        self.tray_notification = False

        # Run on_window_resize when the window is presented:
        def on_window_map(self):
            GLib.idle_add(self.on_window_resize, None, None)

        self.connect("map", on_window_map)

        # Start in background mode if it was enabled in preferences:
        if (self.appconf["default_mode"] == "background"):
            self.suppress_startup_notification = True
            GLib.timeout_add(350, self.exitProgram, self, variaapp, True)
        else:
            self.present()
            self.suppress_startup_notification = False

            if self.appconf["tray_always_visible"] == "true":
                self.start_tray_process(variaapp)

    def filter_download_list(self, button, filter_mode):
        if (button != "no"):
            self.filter_button_show_all.set_active(False)
            self.filter_button_show_downloading.set_active(False)
            self.filter_button_show_completed.set_active(False)
            self.filter_button_show_seeding.set_active(False)
            self.filter_button_show_failed.set_active(False)

            if self.overlay_split_view.get_show_sidebar() and \
                self.overlay_split_view.get_collapsed():

                self.overlay_split_view.set_show_sidebar(False)

        else:
            filter_mode = self.applied_filter

        if (filter_mode == "show_all"):
            self.applied_filter = "show_all"
            for download_thread in self.downloads:
                self.download_rows[download_thread].set_visible(True)
            self.filter_button_show_all.set_active(True)

        else:
            for download_thread in self.downloads:
                self.download_rows[download_thread].set_visible(False)

            if (filter_mode == "show_downloading"):
                self.applied_filter = "show_downloading"
                for download_thread in self.downloads:
                    if (download_thread.download):
                        if download_thread.mode == "regular":
                            if (((download_thread.download.status == "waiting") or (download_thread.download.status == "active"))):
                                self.download_rows[download_thread].set_visible(self.download_rows[download_thread].is_visible)
                        elif download_thread.mode == "torrent":
                            if download_thread.is_complete == False and download_thread.torrent_instance.status().is_seeding == False:
                                self.download_rows[download_thread].set_visible(self.download_rows[download_thread].is_visible)
                        elif download_thread.mode == "video":
                            if download_thread.video_status == "downloading" or download_thread.video_status == "idle":
                                self.download_rows[download_thread].set_visible(self.download_rows[download_thread].is_visible)
                self.filter_button_show_downloading.set_active(True)

            elif (filter_mode == "show_completed"):
                self.applied_filter = "show_completed"
                for download_thread in self.downloads:
                    if (download_thread.download):
                        if download_thread.mode == "regular":
                            if (download_thread.download.status == "complete"):
                                self.download_rows[download_thread].set_visible(self.download_rows[download_thread].is_visible)
                        elif download_thread.mode == "video":
                            if download_thread.video_status == "finished":
                                self.download_rows[download_thread].set_visible(self.download_rows[download_thread].is_visible)
                self.filter_button_show_completed.set_active(True)

            elif (filter_mode == "show_seeding"):
                self.applied_filter = "show_seeding"
                for download_thread in self.downloads:
                    if (download_thread.download):
                        if (download_thread.mode == "torrent") and (download_thread.torrent_instance.status().is_seeding):
                            self.download_rows[download_thread].set_visible(self.download_rows[download_thread].is_visible)
                self.filter_button_show_seeding.set_active(True)

            else:
                self.applied_filter = "show_failed"
                for download_thread in self.downloads:
                    if (download_thread.download):
                        if download_thread.mode == "regular":
                            if (download_thread.download.status == "error"):
                                self.download_rows[download_thread].set_visible(self.download_rows[download_thread].is_visible)
                        elif download_thread.mode == "video":
                            if download_thread.video_status == "error":
                                self.download_rows[download_thread].set_visible(self.download_rows[download_thread].is_visible)
                self.filter_button_show_failed.set_active(True)

    def show_snap_permissions_required_dialog(self):
        dialog_commands_label = Gtk.Label()
        dialog_commands_label.set_wrap(True)
        dialog_commands_label.set_selectable(True)
        dialog_commands_label.set_markup("<b>$</b> sudo snap connect varia:shutdown")

        dialog = Adw.AlertDialog()
        dialog.set_body(_("You are using Varia as a Snap package. There are some functions that you can't use without manually giving Varia some extra permissions. These are:")
                        + "\n\n - " + _("Shutdown on Completion")
                        + "\n\n" + _("To enable these functions you must run these commands in a terminal to give the required permissions and then restart Varia:"))
        dialog.set_extra_child(dialog_commands_label)
        dialog.add_response("ok",  _("OK"))
        dialog.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_close_response("ok")
        dialog.present(self)

    def save_appconf(self):
        with open(os.path.join(self.appdir, 'varia.conf'), 'w') as f:
            json.dump(self.appconf, f)
        print("Config saved")

    def exit_or_tray(self, app, variaapp):
        if self.appconf["use_tray"] == "true":
            self.exitProgram(self, variaapp, True)

        else:
            self.exitProgram(self, variaapp, False)

        return True

    def super_secret_key_combo_key_pressed(self, controller, keyval, keycode, state):
        self.super_secret_key_combo_held_keys.add(keyval)
        self.check_for_super_secret_key_combo()

        return False

    def super_secret_key_combo_key_released(self, controller, keyval, keycode, state):
        self.super_secret_key_combo_held_keys.discard(keyval)

        if self.super_secret_key_combo_timer is not None:
            GLib.source_remove(self.super_secret_key_combo_timer)
            self.super_secret_key_combo_timer = None

        return False

    def check_for_super_secret_key_combo(self):
        required_keys = {
            Gdk.KEY_x,
            Gdk.KEY_a,
            Gdk.KEY_b,
            Gdk.KEY_y,
        }

        if required_keys.issubset(self.super_secret_key_combo_held_keys):
            if self.super_secret_key_combo_timer is None:
                self.super_secret_key_combo_timer = GLib.timeout_add(
                    2000,
                    self.super_secret_key_combo_complete,
                )

    def super_secret_key_combo_complete(self):
        self.super_secret_key_combo_timer = None
        print("Golden Torizo cheat!")

        if hasattr(self, "sidebar_golden_torizo") == False:
            self.sidebar_golden_torizo = Gtk.Label(label="▣▣▣▣▣▣▣\nENERGY")
            self.sidebar_golden_torizo.add_css_class('dim-label')
            self.sidebar_content_box.append(self.sidebar_golden_torizo)

            super_secret_dialog = Adw.PreferencesDialog()
            super_secret_dialog.set_title("Super Secret Cheat Menu")
            super_secret_dialog_page = Adw.PreferencesPage()
            super_secret_dialog_group = Adw.PreferencesGroup()
            super_secret_dialog.add(super_secret_dialog_page)
            super_secret_dialog_page.add(super_secret_dialog_group)

            secret_switchrow_use_ssd = Adw.SwitchRow()
            secret_switchrow_use_ssd.set_title("Use Server Side Window Decorations")
            secret_switchrow_use_ssd.set_subtitle("Must restart Varia for this to take effect.")
            secret_switchrow_use_ssd.connect("notify::active", self.on_secret_switch_use_ssd)
            if self.appconf["use_ssd"] == '1':
                secret_switchrow_use_ssd.set_active("active")

            secret_switchrow_use_kde_css = Adw.SwitchRow()
            secret_switchrow_use_kde_css.set_title("Use KDE Plasma Theme Colors")
            if "FLATPAK_ID" in os.environ:
                secret_switchrow_use_kde_css.set_subtitle("Varia needs (read only) access to xdg-config/gtk-4.0 for this.")
            secret_switchrow_use_kde_css.connect("notify::active", self.on_secret_switch_use_kde_css)
            if self.appconf["use_kde_css"] == '1':
                secret_switchrow_use_kde_css.set_active("active")

            super_secret_dialog_group.add(secret_switchrow_use_ssd)

            if self.issnap == False and os.uname().sysname == 'Linux':
                super_secret_dialog_group.add(secret_switchrow_use_kde_css)

            GLib.idle_add(super_secret_dialog.present, self)
            GLib.timeout_add(25000, self.remove_super_secret_message)

        return GLib.SOURCE_REMOVE

    def remove_super_secret_message(self):
        self.sidebar_content_box.remove(self.sidebar_golden_torizo)
        self.sidebar_golden_torizo = None

    def on_secret_switch_use_ssd(self, switch, state):
        state = switch.get_active()
        if state:
            self.appconf["use_ssd"] = '1'
        else:
            self.appconf["use_ssd"] = '0'

        self.save_appconf()

    def on_secret_switch_use_kde_css(self, switch, state):
        state = switch.get_active()
        if state:
            self.appconf["use_kde_css"] = '1'
            self.gtk_load_css(css="kde_css")
        else:
            self.appconf["use_kde_css"] = '0'
            self.gtk_load_css(load=False)

        self.save_appconf()

    def gtk_load_css(self, css=None, load=True):
        if load:
            if css is not None:
                if css == "kde_css":
                    css = os.path.join(os.path.dirname(os.path.realpath(__file__)), "gtk-kde.css")

                self.gtk_load_css(load=False)

                self.gtk_css_prover = Gtk.CssProvider()
                self.gtk_css_prover.load_from_path(css)

                Gtk.StyleContext.add_provider_for_display(
                    Gdk.Display.get_default(),
                    self.gtk_css_prover,
                    Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
                )

        else:
            if self.gtk_css_prover is not None:
                Gtk.StyleContext.remove_provider_for_display(
                    Gdk.Display.get_default(),
                    self.gtk_css_prover,
                )
                self.gtk_css_prover = None

    def exitProgram(self, app, variaapp, background):
        if background:
            self.set_visible(False)
            self.start_tray_process(variaapp)

            if self.suppress_startup_notification:
                self.suppress_startup_notification = False
                return

            if not self.tray_notification:
                show_notification(_("Background Mode"), _("Continuing the downloads in the background."), variaapp)
                self.tray_notification = True

            print('Background mode')

        else:
            self.terminating = True
            self.all_paused = False

            if (self.is_visible() == False):
                self.set_visible(True)

            # Stop all yt_dlp threads
            for download_thread in self.downloads:
                if hasattr(download_thread, "youtubedl_thread"):
                    download_thread.video_pause_event.set() # The thread must be resumed so it can detect the SystemExit call
                    ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_long(download_thread.youtubedl_thread.ident), ctypes.py_object(SystemExit))

            # Kill the tray icon process
            if self.tray_process:
                self.tray_process.kill()
                self.tray_connection_thread_stop = True

            if self.remote_successful == False:
                self.pause_all(False)
                self.aria2_instance.send_rpc_request("aria2.shutdown")
                exiting_dialog_timeout_ms = 3500 # If we're quitting aria2

            else:
                exiting_dialog_timeout_ms = 0

            exiting_dialog = Adw.AlertDialog()
            exiting_dialog_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=25)
            exiting_dialog.set_child(exiting_dialog_box)
            exiting_dialog_box.set_margin_top(30)
            exiting_dialog_box.set_margin_bottom(30)
            exiting_dialog_box.set_margin_start(60)
            exiting_dialog_box.set_margin_end(60)
            exiting_dialog_spinner = Adw.Spinner()
            exiting_dialog_spinner.set_size_request(30, 30)
            exiting_dialog_box.append(exiting_dialog_spinner)
            exiting_dialog_label = Gtk.Label(label=_("Exiting Varia..."))
            exiting_dialog_label.add_css_class("title-1")
            exiting_dialog_box.append(exiting_dialog_label)
            exiting_dialog.set_can_close(False)
            GLib.idle_add(exiting_dialog.present, self)

            GLib.timeout_add(exiting_dialog_timeout_ms, self.quit_after_waiting, exiting_dialog)

    def quit_after_waiting(self, exiting_dialog):
        exiting_dialog.force_close()
        self.save_window_size()
        self.destroy()

        for thread in threading.enumerate():
            print(thread.name)

        if self.update_executable != None:
            if os.name == 'nt':
                subprocess.Popen([self.update_executable, "/SILENT", "SUPPRESSMSGBOXES", "SP-", "/NOICONS", "/MERGETASKS=\"!desktopicon\"", "&&", os.path.join(os.getcwd(), "variamain.exe")], shell=True)
            else: # Mac
                subprocess.call(('open', self.update_executable))

        return

    def quit_action_received(self, variaapp):
        if (self.terminating == False):
            self.exitProgram(variaapp, variaapp, False)

class MyApp(Adw.Application):
    def __init__(self, appdir, appconf, first_run, aria2cexec, ffmpegexec, sevenzexec, jsruntimeexec, issnap, pkgdatadir, arguments, **kwargs):
        super().__init__(**kwargs)
        GLib.set_application_name("Varia")
        self.connect('activate', self.on_activate, appdir, appconf, first_run, aria2cexec, ffmpegexec, sevenzexec, jsruntimeexec, issnap, pkgdatadir, arguments)
        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", self.quit_action)
        self.add_action(quit_action)
        self.initiated = False

    def do_open(self, files, *args):
        arguments = []

        for item in files:
            path = item.get_path() or item.get_uri()
            if path:
                arguments.append(path)

        print(f"do_open called with arguments: {arguments}")

        if arguments:
            try:
                self.add_downloads(arguments)

            except Exception as e:
                print(f"Direct call failed: {e}. Falling back to idle_add.")
                GLib.idle_add(self.add_downloads, arguments)

        if hasattr(self, 'win'):
            self.win.present()
        else:
            self.activate()

    def on_activate(self, app, appdir, appconf, first_run, aria2cexec, ffmpegexec, sevenzexec, jsruntimeexec, issnap, pkgdatadir, arguments):
        if not hasattr(self, 'win'):
            self.win = MainWindow(application=app, variaapp=self, appdir=appdir, appconf=appconf, first_run=first_run, aria2cexec=aria2cexec, ffmpegexec=ffmpegexec, sevenzexec=sevenzexec, jsruntimeexec=jsruntimeexec, issnap=issnap, pkgdatadir=pkgdatadir)

        try:
            if ((self.win.terminating == False) and ((appconf["default_mode"] == "visible") or (self.initiated == True))):
                self.win.present()
        except:
            return -1

        self.initiated = True

        if len(arguments) > 0:
            self.add_downloads(arguments)

        if self.win.use_ssd:
            # On Windows we use Gtk.ApplicationWindow which causes an issue where the dialogs that are shown on top
            # don't seem to disable (unfocus) the window/widget below - even if it does. So we manually override
            # the realize and close signals of Gtk.Widget for Adw.Dialog to set the parent widget sensitivity
            # to True or False.
            class AdwDialogForWindows(Adw.Dialog):
                def __init__(self, **kwargs):
                    super().__init__(**kwargs)
                    self.connect_after("realize", dialog_show)
                    self.connect_after("closed", dialog_close)

                def present(self, parent=None):
                    if parent is not None:
                        self._parentwidget = parent
                    super().present(parent)

            def dialog_show(dialog):
                if dialog._parentwidget:
                    dialog._parentwidget.set_sensitive(False)

            def dialog_close(dialog):
                if dialog._parentwidget:
                    dialog._parentwidget.set_sensitive(True)

            Adw.Dialog = AdwDialogForWindows

        if (os.uname().sysname == 'Darwin'):
            # On Mac the traffic light buttons overlap with dialogs, so we hide/show them accordingly.
            class AdwDialogForMac(Adw.Dialog):
                def __init__(self, **kwargs):
                    super().__init__(**kwargs)
                    self._mac_title_buttons_hidden = False
                    self.connect_after("realize", self.dialog_show)
                    self.connect_after("closed", self.dialog_close)

                def present(self, parent=None):
                    if parent is not None:
                        self._parentwidget = parent
                    super().present(parent)

                def dialog_show(self, dialog):
                    if self._mac_title_buttons_hidden:
                        return

                    window = self.get_root()
                    self._mac_window = window
                    self._mac_title_buttons_hidden = True
                    window.mac_dialog_count += 1
                    window.update_mac_title_buttons()

                def dialog_close(self, dialog):
                    if not self._mac_title_buttons_hidden:
                        return

                    window = self._mac_window
                    self._mac_title_buttons_hidden = False
                    window.mac_dialog_count -= 1
                    window.update_mac_title_buttons()

            Adw.Dialog = AdwDialogForMac

    def add_downloads(self, arguments):
        torrent_not_enabled_error_shown = False

        if isinstance(arguments, str):
            try:
                import json
                parsed_arguments = json.loads(arguments)

                if isinstance(parsed_arguments, list):
                    arguments = parsed_arguments

            except:
                arguments = [arguments]

        if isinstance(arguments, list) and len(arguments) > 0:
            first_item = arguments[0]

            # Handle custom varia:// protocol
            if isinstance(first_item, str) and first_item.startswith("varia://"):
                parsed = urlparse(first_item)
                params = parse_qs(parsed.query)

                url = params.get("url", [None])[0]
                filename = params.get("filename", [None])[0]
                cookies = params.get("cookies", [None])[0]
                download_type = params.get("type", ["regular"])[0]

                if url:
                    actual_download_type = download_type
                    if url.startswith("magnet:"):
                        actual_download_type = "torrent"

                    if actual_download_type == "video" or actual_download_type == "playlist":
                        from download.videos import on_video_clicked
                        on_video_clicked(None, self.win, url, cookies)
                    elif actual_download_type == "torrent":
                        add_torrent_file(self.win, url)
                    else:
                        on_download_clicked(
                            None, self.win, url, filename, None, actual_download_type, None, False,
                            None, 0, None, cookies
                        )

        for item in arguments:
            if isinstance(item, str) and item.startswith("magnet:"):
                if self.win.appconf['torrent_enabled'] == '0':
                    if torrent_not_enabled_error_shown == False:
                        show_torrent_not_enabled_error(self.win)
                        torrent_not_enabled_error_shown = True

                else:
                    add_torrent_file(self.win, item)

            elif isinstance(item, str) and item.lower().endswith(".torrent"):
                add_torrent_file(self.win, item)

        self.win.present()

    def quit_action(self, action, parameter):
        self.win.quit_action_received(self)

def main(version, aria2cexec, ffmpegexec, sevenzexec, jsruntimeexec, issnap, pkgdatadir, arguments):
    if not start_varia_server():
        send_to_varia_instance(arguments)
        return

    if "FLATPAK_ID" in os.environ:
        appdir = os.path.join('/var', 'data')
    else:
        appdir = os.path.join(os.path.expanduser('~'), '.varia')
        if not os.path.exists(appdir):
            os.makedirs(appdir)

    aria2_state_dir = os.path.join(appdir, 'aria2_state')
    if not os.path.exists(aria2_state_dir):
        os.makedirs(aria2_state_dir)

    def default_download_directory():
        try:
            if GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) and os.path.exists(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)):
                return GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
            elif os.path.exists(os.path.join(os.path.expanduser('~'), 'Downloads')):
                return os.path.join(os.path.expanduser('~'), 'Downloads')
            elif GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_HOME) and os.path.exists(GLib.UserDirectory.DIRECTORY_HOME):
                return GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_HOME)
        except:
            print("Can't find GLib user special dirs.")
            try:
                if os.path.exists(os.path.join(os.path.expanduser('~'), 'Downloads')):
                    return os.path.join(os.path.expanduser('~'), 'Downloads')
                else:
                    return os.path.expanduser("~")
            except:
                print("Can't determine user directory. Falling back on the file directory.")
                return os.path.dirname(os.path.realpath(__file__))

    download_directory = default_download_directory()

    appconf = {
        'window_size': [650, 570],
        'download_speed_limit_enabled': '0',
        'download_speed_limit': '0M',
        'auth': '0',
        'auth_username': '',
        'auth_password': '',
        'download_directory': download_directory,
        'download_simultaneous_amount': '5',
        'download_segments': '5',
        'remote': '0',
        'remote_protocol': 'https://',
        'remote_ip': '',
        'remote_port': '',
        'remote_secret': '',
        'remote_location': '',
        'schedule_enabled': '0',
        'default_mode': 'visible',
        'use_tray': 'false',
        'tray_always_visible': 'false',
        'schedule_mode': 'inclusive',
        'schedule': [],
        'remote_time': '0',
        'cookies_txt': '0',
        'check_for_updates_on_startup_enabled': '0',
        'torrent_seeding_enabled': '1',
        'torrent_seeding_disable_warning_dont_show': '0',
        'torrent_seeding_ratio': [False, '1.0'],
        'torrent_download_directory_custom_enabled': '0',
        'torrent_download_directory': download_directory,
        'torrent_enabled': '1',
        'torrent_always_download_all': '0',
        'torrent_require_encryption': 'false',
        'torrent_peers_ip_lookup': '1',
        'torrent_download_all_without_asking': '0',
        'autostart_on_boot_enabled': 'false',
        'extract_archives': '0',
        'extract_archives_delete_archives': '0',
        'playlist_skip_errors': '0',
        'color_scheme': 'auto',
        'use_ssd': '0',
        'use_kde_css': '0',
        'download_directory_always_ask': '0',
        'yt_skip_ai_dubs': '1'}

    if os.name == 'nt':
        appconf['use_ssd'] = '1'

    elif os.uname().sysname == 'Darwin':
        appconf['use_tray'] = '1'

    global use_ssd
    global application_window

    if os.environ.get("THE_WINDOW_DECORATIONS_ARE_IN_CAPTIVITY", "") == "THE_GALAXY_IS_AT_PEACE":
        use_ssd = True
    else:
        use_ssd = False

    if os.name != 'nt':
        if use_ssd:
            application_window = Gtk.ApplicationWindow
        else:
            application_window = Adw.ApplicationWindow

        stringstorage.setstrings_linux()
        from stringstorage import gettext as _

    if os.path.exists(os.path.join(appdir, 'varia.conf')):
        first_run = False
        with open(os.path.join(appdir, 'varia.conf'), 'r') as f:
            appconf.update(json.load(f))

        if os.path.exists(appconf['download_directory']) == False:
            appconf['download_directory'] = download_directory
            print("Download directory from config not found, reset to default.")

        if appconf['torrent_download_directory_custom_enabled'] == '1' and os.path.exists(appconf['torrent_download_directory']) == False:
            appconf['torrent_download_directory'] = download_directory
            print("Torrent download directory from config not found, reset to default.")

        if appconf['use_ssd'] == '1':
            use_ssd = True
            application_window = Gtk.ApplicationWindow

    else:
        first_run = True
        with open(os.path.join(appdir, 'varia.conf'), 'w') as f:
            json.dump(appconf, f)

    atexit.register(stop_subprocesses_and_exit)
    signal.signal(signal.SIGINT, stop_subprocesses_and_exit)
    sys.excepthook = global_exception_handler

    global MainWindow
    MainWindow = type('MainWindow', (MainWindowBase, application_window), {})

    arguments = json.loads(arguments)
    global myapp
    myapp = MyApp(appdir, appconf, first_run, aria2cexec, ffmpegexec, sevenzexec, jsruntimeexec, issnap, pkgdatadir, arguments, application_id="io.github.giantpinkrobots.varia", flags=Gio.ApplicationFlags.HANDLES_OPEN)
    set_myapp(myapp)

    try:
        myapp.run()

    finally: # Kill subprocesses if they're running (in case of a crash)
        stop_subprocesses_and_exit()

def global_exception_handler(exctype, value, tb):
    traceback.print_exception(exctype, value, tb)
    stop_subprocesses_and_exit()

def stop_subprocesses_and_exit(*args):
    print("*** Varia has stopped ***")

    if "tray_process_global" in locals() and tray_process_global.poll() is None:
        tray_process_global.kill()
        myapp.win.tray_connection_thread_stop = True

    try:
        myapp.win.destroy()
        myapp.quit()
        sys.exit()

    except:
        return

if (__name__ == '__main__'):
    import gettext

    if os.name == 'nt':
        import ctypes
        import locale
        from collections import namedtuple

        def uname_replacement():
            uname_named_tuple = namedtuple("Uname", ["sysname"])
            return uname_named_tuple(sysname="Windows")

        os.uname = uname_replacement

        work_dir = os.getcwd()
        windll = ctypes.windll.kernel32
        lang_id = windll.GetUserDefaultUILanguage()
        current_locale = locale.windows_locale.get(lang_id)
        print(current_locale)

        translation = gettext.translation('varia', localedir='./locale', languages=[current_locale], fallback=True)

        stringstorage.setstrings_win(translation.gettext)
        from stringstorage import gettext as _

        jsruntimeexec = {
            'name': 'quickjs',
            'exec': os.path.join(work_dir, "qjs.exe")
        }

        sys.exit(main(variaVersion, os.path.join(work_dir, "aria2c.exe"), os.path.join(work_dir, "ffmpeg.exe"), os.path.join(work_dir, "7zz.exe"), jsruntimeexec, False, None, json.dumps(sys.argv)))

    elif os.uname().sysname == 'Darwin':
        translation = gettext.translation('varia', localedir='./locale', languages=["en-US"], fallback=True)

        stringstorage.setstrings_win(translation.gettext)
        from stringstorage import gettext as _

        work_dir = os.getcwd()

        if variaVersion == "dev":
            jsruntimeexec = {
                'name': 'quickjs',
                'exec': shutil.which("qjs")
            }
            #aria2cexec = shutil.which("aria2c")
            aria2cexec = os.path.join(work_dir, "aria2c")
            ffmpegexec = shutil.which("ffmpeg")
            sevenzexec = shutil.which("7zz")

        else:
            jsruntimeexec = {
                'name': 'quickjs',
                'exec': os.path.join(work_dir, "qjs")
            }
            aria2cexec = os.path.join(work_dir, "aria2c")
            ffmpegexec = os.path.join(work_dir, "ffmpeg")
            sevenzexec = os.path.join(work_dir, "7zz")

        sys.exit(main(variaVersion, aria2cexec, ffmpegexec, sevenzexec, jsruntimeexec, False, None, json.dumps(sys.argv)))
