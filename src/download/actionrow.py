import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk, Adw, Pango, GLib, Gio
from stringstorage import gettext as _
from download.thread import DownloadThread
from download.details import show_download_details_dialog
import json
import os
import subprocess

def on_download_clicked(button, self, entry, downloadname, download, mode, video_options, paused, dir, percentage, gid, cookies):
    if isinstance(entry, str):
        url = entry
    else:
        url = entry.get_text()
        entry.set_text("")

    if isinstance(url, str):
        url = url.strip().strip('"').strip("'")

    if isinstance(video_options, str):
        video_options = json.loads(video_options)

    if url:
        if downloadname:
            download_item = create_actionrow(self, downloadname)

        else:
            download_item = create_actionrow(self, url)

        download_thread = start_download_thread(
            self, download_item, url, downloadname, download, mode,
            video_options, paused, dir, percentage, gid, cookies
        )

        if paused == False:
            self.all_paused = False

    return download_thread

def start_download_thread(app, download_item, url, downloadname, download, mode, video_options, paused, dir, percentage, gid, cookies):
    download_thread = DownloadThread(
        app,
        url,
        downloadname,
        download,
        mode,
        video_options,
        paused,
        dir,
        percentage,
        gid,
        cookies,
        on_event=lambda worker, event, payload: dispatch_download_event(app, download_item, worker, event, payload),
        request_directory=lambda worker: request_download_directory(app, worker),
        request_torrent_selection=lambda worker: request_torrent_file_selection(app, worker),
    )

    download_item.download_thread = download_thread
    app.downloads.append(download_thread)

    if not hasattr(app, "download_rows"):
        app.download_rows = {}

    app.download_rows[download_thread] = download_item
    download_thread.start()

    return download_thread

def dispatch_download_event(app, download_item, download_thread, event, payload):
    GLib.idle_add(apply_download_event, app, download_item, download_thread, event, payload)

def apply_download_event(app, download_item, download_thread, event, payload):
    if event == "hide_row_controls":
        download_item.pause_button.set_visible(False)
        download_item.progress_bar.set_visible(False)
        download_item.info_button.set_visible(False)

    elif event == "filename":
        download_item.filename_label.set_text(payload["value"])

    elif event == "pause_button":
        paused = payload["paused"]

        if paused:
            download_item.pause_button.get_child().set_from_icon_name("media-playback-start-symbolic")
            download_item.pause_button.set_tooltip_text(_("Resume"))
            download_item.paused_because_exceeds_limit = False

        else:
            download_item.pause_button.get_child().set_from_icon_name("media-playback-pause-symbolic")
            download_item.pause_button.set_tooltip_text(_("Pause"))

    elif event == "download_type":
        icon_name = {
            "regular": "paper-symbolic",
            "torrent": "network-wired-symbolic",
            "video": "camera-video-symbolic",
            "playlist": "playlist-symbolic",
        }[payload["value"]]
        download_item.type_icon.set_from_icon_name(icon_name)
        download_item.spinner.set_visible(False)
        download_item.type_icon.set_visible(True)

    elif event == "message" or event == "speed_text":
        download_item.speed_label.set_text(payload["value"])

    elif event == "tooltip":
        download_item.set_tooltip_text(payload["value"])

    elif event == "progress":
        download_item.progress_bar.set_fraction(payload["fraction"])
        download_item.percentage_label.set_text(payload["percentage"])

    elif event == "extraction_started":
        download_item.speed_label.set_text(_("Extracting"))
        download_item.pause_button.set_visible(False)
        download_item.progress_bar.add_css_class("warning")

    elif event == "extraction_finished":
        download_item.pause_button.set_visible(True)

    elif event == "completed":
        download_item.progress_bar.set_fraction(1)
        download_item.progress_bar.add_css_class("success")
        download_item.stop_button.remove_css_class("destructive-action")
        download_item.stop_button.set_icon_name("process-stop-symbolic")
        download_item.percentage_label.set_visible(False)
        pause_button_set_open_mode(download_item.pause_button, app, download_item)

    elif event == "failed":
        download_item.spinner.set_visible(False)

        if payload["fraction"] is not None:
            download_item.progress_bar.set_fraction(payload["fraction"])

        download_item.progress_bar.add_css_class("error")
        pause_button_set_retry_mode(download_item.pause_button, app, download_item)
        download_item.stop_button.remove_css_class("destructive-action")
        download_item.stop_button.set_icon_name("process-stop-symbolic")

    elif event == "removed":
        app.download_list.remove(download_item)
        app.download_rows.pop(download_thread, None)

    elif event == "collection_changed":
        app.check_all_status()

    elif event == "filter_downloads":
        app.filter_download_list("no", app.applied_filter)

    return GLib.SOURCE_REMOVE

def request_download_directory(app, download_thread):
    def show_dialog():
        app.present()
        Gtk.FileDialog().select_folder(
            app, None, on_download_directory_selected, app, download_thread
        )

    GLib.idle_add(show_dialog)

def request_torrent_file_selection(app, download_thread):
    def show_dialog():
        from download.torrents import torrent_select_files_dialog
        torrent_select_files_dialog(download_thread, app)

    GLib.idle_add(show_dialog)

def on_download_directory_selected(dialog, result, app, download_thread):
    try:
        download_thread.new_selected_directory = dialog.select_folder_finish(result).get_path()
    except GLib.GError as exception:
        if (exception.domain == "gtk-dialog-error-quark" and exception.code == 2) == False:
            error_dialog = Adw.AlertDialog()
            error_dialog.set_body(_("Failed to open directory."))
            error_dialog.add_response("ok", _("OK"))
            error_dialog.set_default_response("ok")
            error_dialog.set_close_response("ok")
            error_dialog.present(app)
    finally:
        download_thread.directory_selection_event.set()

def create_actionrow(self, filename):
    download_item = Adw.Bin()

    download_item.add_css_class('card')

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    box_1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
    box_1.set_margin_bottom(6)

    box_2 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    box_2.set_margin_start(10)
    box_2.set_margin_end(10)
    box_2.set_margin_top(8)
    box_2.set_margin_bottom(10)
    download_item.set_child(box_2)

    percentage_and_filename_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
    percentage_and_filename_box.set_margin_bottom(2)

    download_spinner = Adw.Spinner()
    download_spinner.set_margin_end(6)

    download_type_icon = Gtk.Image()
    download_type_icon.add_css_class("dimmed")
    download_type_icon.set_margin_end(6)
    download_type_icon.set_visible(False)

    percentage_and_filename_box.append(download_spinner)
    percentage_and_filename_box.append(download_type_icon)

    percentage_label = Gtk.Label(label=_("{number}%").replace("{number}", "0"))
    percentage_label.set_halign(Gtk.Align.START)
    percentage_label.add_css_class("dim-label")
    percentage_label.set_margin_end(4)
    percentage_and_filename_box.append(percentage_label)

    filename_label = Gtk.Label(label=str(filename))
    filename_label.set_ellipsize(Pango.EllipsizeMode.END)
    filename_label.set_halign(Gtk.Align.START)
    percentage_and_filename_box.append(filename_label)

    box.append(percentage_and_filename_box)

    progress_bar = Gtk.ProgressBar()

    speed_label = Gtk.Label()
    speed_label.set_ellipsize(Pango.EllipsizeMode.END)
    speed_label.set_halign(Gtk.Align.START)
    speed_label.add_css_class("dim-label")
    box.append(speed_label)

    button_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
    button_box.set_margin_start(10)

    info_button = Gtk.Button.new_from_icon_name("info-outline-symbolic")
    info_button.set_valign(Gtk.Align.CENTER)
    info_button.add_css_class("circular")
    info_button.connect("clicked", show_download_details_dialog, self, download_item)
    info_button.set_tooltip_text(_("Download Details"))
    button_box.append(info_button)

    pause_button = Gtk.Button.new_from_icon_name("media-playback-pause-symbolic")
    pause_button.set_valign(Gtk.Align.CENTER)
    pause_button.add_css_class("circular")
    pause_button.connect_handler_id = pause_button.connect("clicked", on_pause_clicked, self, pause_button, download_item, False, True)
    pause_button.set_retry_mode = pause_button_set_retry_mode
    pause_button.set_open_mode = pause_button_set_open_mode
    pause_button.set_tooltip_text(_("Pause"))
    button_box.append(pause_button)

    stop_button = Gtk.Button.new_from_icon_name("media-playback-stop-symbolic")
    stop_button.set_valign(Gtk.Align.CENTER)
    stop_button.add_css_class("circular")
    stop_button.add_css_class("destructive-action")
    stop_button.connect("clicked", on_stop_clicked, self, download_item)
    stop_button.set_tooltip_text(_("Stop"))
    button_box.append(stop_button)

    box_1.append(box)

    box_1_expanding_box = Gtk.Box()
    Gtk.Widget.set_hexpand(box_1_expanding_box, True)
    box_1.append(box_1_expanding_box)

    box_1.append(button_box)
    box_2.append(box_1)
    box_2.append(progress_bar)

    self.download_list.prepend(download_item)
    GLib.idle_add(self.content_root_overlay.remove_overlay, self.status_page_widget)

    download_item.spinner = download_spinner
    download_item.type_icon = download_type_icon
    download_item.percentage_label = percentage_label
    download_item.progress_bar = progress_bar
    download_item.speed_label = speed_label
    download_item.pause_button = pause_button
    download_item.stop_button = stop_button
    download_item.filename_label = filename_label
    download_item.info_button = info_button

    return download_item

def on_pause_clicked(button, self, pause_button, download_item, force_pause, run_pause_function):
    if download_item.download_thread.paused and force_pause == False:
        download_item.download_thread.resume()

    else:
        download_item.download_thread.pause()

def on_stop_clicked(button, self, download_item):
    download_item.download_thread.stop()

def pause_button_set_retry_mode(button, self, download_item):
    GLib.idle_add(button.set_icon_name, "view-refresh-symbolic")
    button.disconnect(button.connect_handler_id)
    button.connect_handler_id = button.connect("clicked", pause_button_on_retry_clicked, self, download_item)
    button.set_tooltip_text(_("Retry"))

def pause_button_set_open_mode(button, self, download_item):
    GLib.idle_add(button.set_icon_name, "application-x-executable-symbolic")
    button.disconnect(button.connect_handler_id)
    button.connect_handler_id = button.connect("clicked", pause_button_on_open_clicked, self, download_item)
    button.set_tooltip_text(_("Open File"))

def pause_button_on_retry_clicked(button, self, download_item):
    if download_item.download_thread.mode == "playlist":
        downloaddir = os.path.join(download_item.download_thread.downloaddir, "..") # Playlists download into a subdirectory,
                                                                    # so we need to take the above directory
    else:
        downloaddir = download_item.download_thread.downloaddir

    new_download_gid = getattr(download_item.download_thread, 'gid', None)

    new_download_item = on_download_clicked(None, self, download_item.download_thread.url, download_item.download_thread.downloadname,
        None, download_item.download_thread.mode, download_item.download_thread.video_options, False, downloaddir, 0, new_download_gid, cookies=download_item.download_thread.cookies)

    new_row = self.download_rows[new_download_item]
    current_row = self.download_rows[download_item.download_thread]
    self.download_list.reorder_child_after(new_row, current_row)
    self.downloads.remove(new_download_item)
    self.downloads.insert(self.downloads.index(download_item.download_thread), new_download_item)

    download_item.download_thread.stop()

def pause_button_on_open_clicked(button, self, download_item):
    if os.path.exists(download_item.download_thread.filepath):
        if (os.uname().sysname == 'Darwin'):
            subprocess.call(('open', download_item.download_thread.filepath))
        else:
            Gio.AppInfo.launch_default_for_uri("file://" + download_item.download_thread.filepath, None)
