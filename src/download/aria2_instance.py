import os
import subprocess
import json
import time
import gi
import requests
import socket
import ctypes
import signal
gi.require_version('Gtk', '4.0')
from gi.repository import GLib

class Aria2Instance:
    def __init__(self, appconf, aria2cexec, appdir):

        self.address = "http://localhost"
        self.port = "6801"
        self.appconf = appconf
        self.aria2cexec = aria2cexec
        self.appdir = appdir

    def start_subprocess(self):
        import secrets
        import string

        # Generate a random 32-character secret for this session:
        self.session_secret = ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(32))

        aria2_config = [
            "--enable-rpc",
            "--rpc-listen-port=" + self.port,
            "--rpc-listen-all=false",
            "--rpc-secret=" + self.session_secret,
            "--allow-overwrite=false",
            "--min-split-size=1M",
            "--http-accept-gzip=true",
            "--disk-cache=128M",
            "--split=32",
            "--max-connection-per-server=16",
            "--file-allocation=none",
            "--always-resume=true",
            "--save-session-interval=10",
            "--state-dir=" + os.path.join(self.appdir, 'aria2_state'),
            # Disable torrent features of aria2-next:
            "--enable-peer-exchange=false",
            "--enable-dht=false",
            "--enable-dht6=false",
            "--bt-enable-lpd=false",
            "--follow-torrent=false",
            "--check-integrity=false",
            "--bt-max-peers=0"]

        if os.name != 'nt' and os.uname().sysname != 'Darwin': # Running Linux
            libc = ctypes.CDLL("libc.so.6", use_errno=True)

            PR_SET_PDEATHSIG = 1
            SIGTERM = signal.SIGTERM

            def setup():
                res = libc.prctl(PR_SET_PDEATHSIG, SIGTERM)
                if res != 0:
                    err = ctypes.get_errno()
                    raise OSError(err, "prctl(PR_SET_PDEATHSIG) failed")

        else:
            def setup(): # On other operating systems
                pass

        if (self.appconf['remote'] == '0'):
            if (os.name == 'nt'):
                import win32job

                CREATE_NEW_PROCESS_GROUP = 0x00000200
                self.aria2c_subprocess = subprocess.Popen([self.aria2cexec] + aria2_config, creationflags=CREATE_NEW_PROCESS_GROUP, shell=True)
                self.aria2c_job = win32job.CreateJobObject(None, "")

                info = win32job.QueryInformationJobObject(self.aria2c_job, win32job.JobObjectExtendedLimitInformation)
                info["BasicLimitInformation"]["LimitFlags"] |= (win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)

                win32job.SetInformationJobObject(self.aria2c_job, win32job.JobObjectExtendedLimitInformation, info)
                win32job.AssignProcessToJobObject(self.aria2c_job, self.aria2c_subprocess._handle)

            else:
                if hasattr(os, 'posix_fallocate'):
                    #aria2_config.append("--file-allocation=falloc") # Set fallocate on Linux for better performance / Actually disabling this now
                    #print("fallocate enabled.")
                    self.aria2c_subprocess = subprocess.Popen([self.aria2cexec] + aria2_config, preexec_fn=setup, start_new_session=True)

                else:
                    self.aria2c_subprocess = subprocess.Popen([self.aria2cexec] + aria2_config, preexec_fn=setup, start_new_session=True)

    def send_rpc_request(self, method):
        try:
            if self.appconf['remote'] == '0':
                secret = self.session_secret
            else:
                secret = self.appconf['remote_secret']

            token = "token:" + secret
            json_request = {
                "jsonrpc": "2.0",
                "id": "1",
                "method": method,
                "params":[token]
            }

            request = requests.post(f"{self.address}:{self.port}/jsonrpc", headers={'Content-Type': 'application/json'}, data=json.dumps(json_request))
            request.raise_for_status()
            return "result" in request.json()

        except:
            return -1

    def check_port_is_taken(self):
        connection = socket.socket(socket.AF_INET, socket.SOCK_STREAM)

        try:
            connection.bind((self.address, int(self.port)))
            in_use = False
        except:
            in_use = True
        finally:
            connection.close()

        return in_use

    def set_address_and_port(self, address, port):
        self.address = address
        self.port = port

    def ensure_aria2_running(self, seconds):
        start_time = time.time()

        while True:
            response = self.send_rpc_request("aria2.getVersion")
            if response != -1:
                return 0

            if (time.time() - start_time) >= seconds:
                return -1

            time.sleep(0.1)
