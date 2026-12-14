# -*- coding: utf-8 -*-
"""A tiny in-process SSH server used by the end-to-end tests.

It accepts exactly one username/password, runs every exec request through a
real POSIX shell (Git Bash on Windows) with HOME pointed at a scratch
directory, and supports public-key auth. That is enough to exercise
auto_ssh.configure() against a real SSH transport without a Linux box.
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional

import paramiko


def find_posix_shell() -> Optional[str]:
    found = shutil.which("sh") or shutil.which("bash")
    if found:
        return found
    if os.name == "nt":
        for candidate in (
            r"C:\Soft\Git\bin\sh.exe",
            r"C:\Program Files\Git\bin\sh.exe",
            r"C:\Program Files\Git\usr\bin\sh.exe",
            r"C:\Program Files (x86)\Git\bin\sh.exe",
        ):
            if Path(candidate).is_file():
                return candidate
    return None


def to_shell_path(path: Path) -> str:
    """Turn C:\\a\\b into /c/a/b so a MSYS shell can use it as $HOME."""
    text = str(path)
    if os.name != "nt":
        return text
    text = text.replace("\\", "/")
    if len(text) > 1 and text[1] == ":":
        return "/" + text[0].lower() + text[2:]
    return text


class _Server(paramiko.ServerInterface):
    def __init__(self, owner: "FakeSSHD") -> None:
        self.owner = owner

    def get_allowed_auths(self, username: str) -> str:
        return "password,publickey"

    def check_auth_password(self, username: str, password: str) -> int:
        if username == self.owner.username and password == self.owner.password:
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def check_auth_publickey(self, username: str, key: paramiko.PKey) -> int:
        # Any key is accepted so the verify step can be tested without
        # modelling per-key ACLs.
        if username == self.owner.username:
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def check_channel_request(self, kind: str, chanid: int) -> int:
        if kind == "session":
            return paramiko.OPEN_SUCCEEDED
        return paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_exec_request(self, channel, command: bytes) -> bool:
        text = command.decode("utf-8", "replace")
        threading.Thread(target=self.owner.handle_exec, args=(channel, text),
                         daemon=True).start()
        return True


class FakeSSHD:
    def __init__(self, home: Path, username: str = "tester", password: str = "pw",
                 shell: Optional[str] = None, windows: bool = False) -> None:
        self.home = Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        self.username = username
        self.password = password
        self.shell = shell or find_posix_shell()
        self.windows = windows
        self.powershell = shutil.which("powershell") or shutil.which("pwsh")
        self.programdata = self.home.parent / "programdata"
        self.programdata.mkdir(parents=True, exist_ok=True)
        self.host_key = paramiko.RSAKey.generate(2048)
        self.commands: list[str] = []
        self.env = os.environ.copy()
        self.env["HOME"] = to_shell_path(self.home)
        # Defence in depth: never let an accidental PowerShell call touch the
        # real profile of whoever runs the tests.
        self.env["USERPROFILE"] = str(self.home)
        self.env["ProgramData"] = str(self.programdata)

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.sock.settimeout(0.3)
        self.port = self.sock.getsockname()[1]
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)

    # -- lifecycle -------------------------------------------------------- #
    def start(self) -> "FakeSSHD":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        try:
            self.sock.close()
        except OSError:
            pass
        self._thread.join(timeout=5)

    def __enter__(self) -> "FakeSSHD":
        return self.start()

    def __exit__(self, *exc_info) -> None:
        self.stop()

    # -- internals -------------------------------------------------------- #
    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._session, args=(conn,), daemon=True).start()

    def _session(self, conn: socket.socket) -> None:
        transport = paramiko.Transport(conn)
        transport.add_server_key(self.host_key)
        try:
            transport.start_server(server=_Server(self))
        except Exception:
            transport.close()
            return
        try:
            while transport.is_active() and not self._stop.is_set():
                try:
                    channel = transport.accept(0.3)
                except Exception:
                    break
                if channel is not None:
                    channel.settimeout(60)
        finally:
            transport.close()

    def handle_exec(self, channel, command: str) -> None:
        if self.windows:
            self._handle_exec_windows(channel, command)
            return
        self.commands.append(command)
        try:
            if command.strip() == "uname -s":
                # The test host may itself be Windows; always look like Linux.
                channel.sendall(b"Linux\n")
                channel.send_exit_status(0)
                time.sleep(0.1)  # let the client see exec success before EOF
                return
            if command.strip() == "sh -s":
                script = b""
                while True:
                    chunk = channel.recv(65536)
                    if not chunk:
                        break
                    script += chunk
                proc = subprocess.run([self.shell, "-s"], input=script,
                                      capture_output=True, env=self.env, timeout=60)
            else:
                proc = subprocess.run([self.shell, "-c", command],
                                      capture_output=True, env=self.env, timeout=60)
            if proc.stdout:
                channel.sendall(proc.stdout)
            if proc.stderr:
                channel.send_stderr(proc.stderr)
            channel.send_exit_status(proc.returncode)
        except Exception:
            try:
                channel.send_exit_status(1)
            except Exception:
                pass
        finally:
            try:
                channel.close()
            except Exception:
                pass

    def _handle_exec_windows(self, channel, command: str) -> None:
        """Pretend to be a Windows OpenSSH server running a cmd shell."""
        self.commands.append(command)
        try:
            if command.strip() == "uname -s":
                channel.send_exit_status(1)
                time.sleep(0.1)  # let the client see exec success before EOF
                return
            match = re.search(r"-EncodedCommand\s+(\S+)", command)
            if not match:
                channel.send_stderr(b"unsupported command\n")
                channel.send_exit_status(1)
                return
            env = os.environ.copy()
            env["USERPROFILE"] = str(self.home)
            env["ProgramData"] = str(self.programdata)
            proc = subprocess.run(
                [self.powershell, "-NoProfile", "-NonInteractive",
                 "-EncodedCommand", match.group(1)],
                capture_output=True, env=env, timeout=120,
            )
            if proc.stdout:
                channel.sendall(proc.stdout)
            if proc.stderr:
                channel.send_stderr(proc.stderr)
            channel.send_exit_status(proc.returncode)
        except Exception:
            try:
                channel.send_exit_status(1)
            except Exception:
                pass
        finally:
            try:
                channel.close()
            except Exception:
                pass
