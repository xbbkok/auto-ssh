# -*- coding: utf-8 -*-
"""End-to-end tests: real paramiko transport, real POSIX shell, no network.

A small SSH server (tests/fake_sshd.py) listens on 127.0.0.1 and runs the
install script through Git Bash with HOME pointed at a scratch directory.
"""

from __future__ import annotations

import socket
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import paramiko

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import auto_ssh  # noqa: E402
from fake_sshd import FakeSSHD, find_posix_shell  # noqa: E402


class FakeSSHDEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.shell = find_posix_shell()
        if not cls.shell:
            raise unittest.SkipTest("no POSIX shell available for the fake sshd")

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        # The fake server's host key must not be checked against the real
        # ~/.ssh/known_hosts, which may already hold 127.0.0.1 entries.
        patcher = mock.patch.object(paramiko.SSHClient, "load_system_host_keys",
                                    lambda self, *a, **k: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.local = auto_ssh.Context(self.tmp / "local_ssh")
        self.local.ensure()
        self.pub = auto_ssh.generate_keypair(self.local, lambda _m: None)
        self.key_text = auto_ssh.read_public_key(self.pub)
        self.server = FakeSSHD(self.tmp / "remote_home", shell=self.shell).start()
        self.settings = auto_ssh.Settings(
            host="127.0.0.1",
            port=self.server.port,
            user="tester",
            password="pw",
            key_path=str(self.pub),
            timeout=8,
        )
        self.key_file = self.server.home / ".ssh" / "authorized_keys"

    def tearDown(self) -> None:
        self.server.stop()
        self._tmp.cleanup()

    def run_configure(self):
        logs: list[str] = []
        result = auto_ssh.configure(
            self.settings, self.local, log=logs.append,
            verifier=auto_ssh.verify_with_paramiko,
        )
        return result, logs

    def test_install_then_publickey_verify(self) -> None:
        result, logs = self.run_configure()
        self.assertEqual(result["exit_code"], auto_ssh.EXIT_OK, "\n".join(logs))
        self.assertEqual(result["installed"], "INSTALLED")
        self.assertTrue(result["verified"])
        self.assertTrue(self.key_file.is_file())
        self.assertIn(self.key_text, self.key_file.read_text(encoding="utf-8").splitlines())
        self.assertTrue(any("sh -s" in command for command in self.server.commands))

    def test_second_run_is_idempotent(self) -> None:
        self.run_configure()
        result, logs = self.run_configure()
        self.assertEqual(result["exit_code"], auto_ssh.EXIT_OK, "\n".join(logs))
        self.assertEqual(result["installed"], "ALREADY_PRESENT")
        lines = [line for line in self.key_file.read_text(encoding="utf-8").splitlines()
                 if line.strip()]
        self.assertEqual(lines.count(self.key_text), 1)

    def test_existing_key_without_trailing_newline_is_kept(self) -> None:
        ssh_dir = self.server.home / ".ssh"
        ssh_dir.mkdir(parents=True, exist_ok=True)
        (ssh_dir / "authorized_keys").write_text("ssh-rsa AAAOLDKEY old@host",
                                                encoding="utf-8")
        result, logs = self.run_configure()
        self.assertEqual(result["exit_code"], auto_ssh.EXIT_OK, "\n".join(logs))
        content = self.key_file.read_text(encoding="utf-8")
        self.assertIn("ssh-rsa AAAOLDKEY old@host", content.splitlines())
        self.assertIn(self.key_text, content.splitlines())

    def test_wrong_password_maps_to_exit_2(self) -> None:
        self.settings.password = "definitely-wrong"
        with self.assertRaises(auto_ssh.Failure) as caught:
            auto_ssh.configure(self.settings, self.local, log=lambda _m: None,
                               verifier=auto_ssh.verify_with_paramiko)
        self.assertEqual(caught.exception.code, auto_ssh.EXIT_AUTH)

    def test_closed_port_maps_to_exit_5(self) -> None:
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe.bind(("127.0.0.1", 0))
        closed_port = probe.getsockname()[1]
        probe.close()
        self.settings.port = closed_port
        self.settings.timeout = 3
        with self.assertRaises(auto_ssh.Failure) as caught:
            auto_ssh.configure(self.settings, self.local, log=lambda _m: None,
                               verifier=auto_ssh.verify_with_paramiko)
        self.assertEqual(caught.exception.code, auto_ssh.EXIT_NETWORK)

    def test_windows_remote_install(self) -> None:
        if not (shutil.which("powershell") or shutil.which("pwsh")):
            self.skipTest("needs Windows PowerShell")
        windows_home = self.tmp / "windows_home"
        server = FakeSSHD(windows_home, shell=self.shell, windows=True).start()
        self.addCleanup(server.stop)
        settings = auto_ssh.Settings(
            host="127.0.0.1", port=server.port, user="tester", password="pw",
            key_path=str(self.pub), timeout=8,
        )
        result = auto_ssh.configure(settings, self.local, log=lambda _m: None,
                                    verifier=auto_ssh.verify_with_paramiko)
        self.assertEqual(result["installed"], "INSTALLED")
        key_file = windows_home / ".ssh" / "authorized_keys"
        self.assertTrue(key_file.is_file())
        self.assertIn(self.key_text, key_file.read_text(encoding="utf-8").splitlines())


if __name__ == "__main__":
    unittest.main(verbosity=2)
