import socket
import time
import threading
import json
import sys
from gi.repository import GLib

global myapp
myapp = None
varia_server_host = '127.0.0.1'
varia_server_port = 54682

def set_myapp(app):
    global myapp
    myapp = app
    if sys.platform == 'darwin':
        GLib.idle_add(register_url_handler)

if sys.platform == 'darwin':
    from Foundation import NSObject, NSAppleEventManager

    class URLHandler(NSObject):
        def handleURL_withReply_(self, event, reply):
            url = event.paramDescriptorForKeyword_(0x2D2D2D2D).stringValue() # URL
            if url and myapp is not None:
                GLib.idle_add(myapp.add_downloads, [str(url)])

    url_handler = URLHandler.alloc().init()

    def register_url_handler():
        NSAppleEventManager.sharedAppleEventManager().setEventHandler_andSelector_forEventClass_andEventID_(
            url_handler, b'handleURL:withReply:', 0x4755524C, 0x4755524C) # "GURL"

def handle_connection(sock):
    while True:
        try:
            conn, _ = sock.accept()
            data_chunks = []

            while True:
                chunk = conn.recv(1024)
                if not chunk:
                    break
                data_chunks.append(chunk)

            data = b"".join(data_chunks).decode()

            if data and myapp is not None:
                try:
                    json_data = json.loads(data)
                    GLib.idle_add(myapp.add_downloads, json_data)

                except json.JSONDecodeError:
                    pass

            conn.close()

        except Exception:
            pass

        time.sleep(0.5)

def start_varia_server():
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)

    try:
        server.bind((varia_server_host, varia_server_port))

    except OSError:
        return False # Another Varia instance is already running

    server.listen(1)
    threading.Thread(target=handle_connection, args=(server,), daemon=True).start()
    return True

def send_to_varia_instance(message):
    try:
        with socket.create_connection((varia_server_host, varia_server_port), timeout=2) as sock:
            sock.sendall(message.encode())

    except OSError:
        print("Couldn't contact existing instance.")
