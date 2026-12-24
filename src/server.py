import socket
import time
import threading
import json
from gi.repository import GLib

global myapp
myapp = None
varia_server_host = '127.0.0.1'
varia_server_port = 54682

def set_myapp(app):
    global myapp
    myapp = app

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
