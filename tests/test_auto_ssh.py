# -*- coding: utf-8 -*-
"""Offline tests for auto_ssh.py: no network, no real ~/.ssh, no password."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import auto_ssh  # noqa: E402
from fake_sshd import find_posix_shell  # noqa: E402

FAKE_KEY = ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAbcdefghijklmnopqrstuvwxyz0123456789"
            " tester@example")
SH = find_posix_shell()


class TempContext(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.ctx = auto_ssh.Context(self.tmp / ".ssh")
        self.settings = auto_ssh.Settings(host="192.168.1.100", user="tester", password="pw")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write_key(self) -> Path:
        self.ctx.ensure()
        path = self.ctx.ssh_dir / "id_ed25519.pub"
        path.write_text(FAKE_KEY + "\n", encoding="utf-8")
        return path


class PublicKeyTests(TempContext):
    def test_pick_prefers_ed25519_over_rsa(self) -> None:
        self.ctx.ensure()
        (self.ctx.ssh_dir / "id_rsa.pub").write_text(
            "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQ test@host\n", encoding="utf-8")
        self.assertEqual(auto_ssh.pick_public_key(self.ctx, None).name, "id_rsa.pub")
        (self.ctx.ssh_dir / "id_ed25519.pub").write_text(FAKE_KEY + "\n", encoding="utf-8")
        self.assertEqual(auto_ssh.pick_public_key(self.ctx, None).name, "id_ed25519.pub")

    def test_explicit_key_missing_is_an_error(self) -> None:
        with self.assertRaises(auto_ssh.Failure) as caught:
            auto_ssh.pick_public_key(self.ctx, str(self.tmp / "nope.pub"))
        self.assertEqual(caught.exception.code, auto_ssh.EXIT_NO_KEY)

    def test_explicit_private_key_path_finds_sibling_pub(self) -> None:
        public = self.write_key()
        private_like = auto_ssh.private_key_for(public)
        self.assertEqual(auto_ssh.pick_public_key(self.ctx, str(private_like)), public)

    def test_reads_first_non_empty_line(self) -> None:
        path = self.tmp / "k.pub"
        path.write_text(f"\n\n{FAKE_KEY}\n\n", encoding="utf-8")
        self.assertEqual(auto_ssh.read_public_key(path), FAKE_KEY)

    def test_rejects_garbage(self) -> None:
        path = self.tmp / "bad.pub"
        path.write_text("this is not a public key\n", encoding="utf-8")
        with self.assertRaises(auto_ssh.Failure) as caught:
            auto_ssh.read_public_key(path)
        self.assertEqual(caught.exception.code, auto_ssh.EXIT_NO_KEY)

    def test_rejects_single_quote_in_comment(self) -> None:
        path = self.tmp / "q.pub"
        path.write_text(FAKE_KEY + " it's me\n", encoding="utf-8")
        with self.assertRaises(auto_ssh.Failure):
            auto_ssh.read_public_key(path)

    def test_private_key_for_strips_pub_suffix(self) -> None:
        path = Path("/home/tester/.ssh/id_ed25519.pub")
        self.assertEqual(auto_ssh.private_key_for(path), Path("/home/tester/.ssh/id_ed25519"))

    @unittest.skipUnless(shutil.which("ssh-keygen"), "ssh-keygen not installed")
    def test_generate_keypair_creates_usable_unprotected_key(self) -> None:
        pub = auto_ssh.generate_keypair(self.ctx, lambda _m: None)
        self.assertTrue(pub.is_file())
        self.assertTrue(auto_ssh.read_public_key(pub).startswith("ssh-ed25519 "))
        self.assertFalse(auto_ssh.key_has_passphrase(auto_ssh.private_key_for(pub)))

    def test_paramiko_fallback_when_ssh_keygen_missing(self) -> None:
        import paramiko

        real_which = shutil.which

        def fake_which(name, *args, **kwargs):
            return None if name == "ssh-keygen" else real_which(name, *args, **kwargs)

        with mock.patch.object(auto_ssh.shutil, "which", fake_which):
            pub = auto_ssh.generate_keypair(self.ctx, lambda _m: None)
        self.assertEqual(pub.name, "id_rsa.pub")
        text = auto_ssh.read_public_key(pub)
        self.assertTrue(text.startswith("ssh-rsa "))
        key = paramiko.RSAKey.from_private_key_file(
            str(auto_ssh.private_key_for(pub)))
        self.assertIn(key.get_base64(), text)


class InstallScriptTests(TempContext):
    def test_posix_script_is_safe_and_idempotent(self) -> None:
        script = auto_ssh.posix_install_script(FAKE_KEY)
        self.assertIn("umask 077", script)
        self.assertIn('chmod 700 "$d"', script)
        self.assertIn('chmod 600 "$f"', script)
        self.assertIn("grep -qxF", script)
        self.assertNotIn("authorized_keys.old", script)  # never rewrites/deletes the file
        self.assertIn("restorecon", script)
        self.assertIn(f"KEY='{FAKE_KEY}'", script)
        self.assertIn("AUTO_SSH_RESULT=INSTALLED", script)

    @unittest.skipUnless(SH, "posix shell (Git Bash) not available")
    def test_posix_script_really_installs_once(self) -> None:
        home = self.tmp / "home"
        script = auto_ssh.posix_install_script(FAKE_KEY)

        def run() -> str:
            proc = subprocess.run(
                [SH, "-c", 'HOME="$PWD/home" exec sh -s'],
                cwd=str(self.tmp), input=script, capture_output=True, text=True,
                timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return proc.stdout

        first = run()
        self.assertIn("AUTO_SSH_RESULT=INSTALLED", first)
        second = run()
        self.assertIn("AUTO_SSH_RESULT=ALREADY_PRESENT", second)

        key_file = home / ".ssh" / "authorized_keys"
        lines = [line for line in key_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(lines, [FAKE_KEY])

    def test_windows_script_uses_acl_hardening(self) -> None:
        script = auto_ssh.windows_install_script(FAKE_KEY)
        self.assertIn("authorized_keys", script)
        self.assertIn("icacls", script)
        self.assertIn("S-1-5-18", script)
        self.assertIn("administrators_authorized_keys", script)
        self.assertIn("S-1-5-32-544", script)
        self.assertIn("Match", script)
        self.assertIn("[IO.File]::WriteAllText", script)
        self.assertNotIn("Add-Content", script)
        self.assertIn(f"$key = '{FAKE_KEY}'", script)

    def test_parse_install_output(self) -> None:
        self.assertEqual(auto_ssh.parse_install_output("AUTO_SSH_RESULT=INSTALLED\n"), "INSTALLED")
        self.assertEqual(auto_ssh.parse_install_output("AUTO_SSH_RESULT=ALREADY_PRESENT"), "ALREADY_PRESENT")
        self.assertEqual(auto_ssh.parse_install_output("nothing here"), "")


class SshConfigTests(TempContext):
    def test_write_alias_then_skip_duplicate(self) -> None:
        key = self.write_key()
        self.assertTrue(auto_ssh.write_alias(self.ctx, "web", self.settings,
                                             auto_ssh.private_key_for(key)))
        config = (self.ctx.ssh_dir / "config").read_text(encoding="utf-8")
        self.assertIn("Host web", config)
        self.assertIn("HostName 192.168.1.100", config)
        self.assertIn("User tester", config)
        self.assertNotIn("Port 22", config)  # default port deliberately omitted

        self.assertFalse(auto_ssh.write_alias(self.ctx, "web", self.settings,
                                              auto_ssh.private_key_for(key)))
        config = (self.ctx.ssh_dir / "config").read_text(encoding="utf-8")
        self.assertEqual(config.count("Host web"), 1)

    def test_custom_port_is_written(self) -> None:
        key = self.write_key()
        self.settings.port = 2222
        self.assertTrue(auto_ssh.write_alias(self.ctx, "web", self.settings,
                                             auto_ssh.private_key_for(key)))
        self.assertIn("Port 2222", (self.ctx.ssh_dir / "config").read_text(encoding="utf-8"))

    def test_alias_exists_needs_exact_host_token(self) -> None:
        self.assertTrue(auto_ssh.alias_exists("Host web\n  HostName x\n", "web"))
        self.assertFalse(auto_ssh.alias_exists("Host web-old\n", "web"))
        self.assertFalse(auto_ssh.alias_exists("# Host web\n", "web"))

    def test_bad_alias_rejected(self) -> None:
        key = self.write_key()
        with self.assertRaises(auto_ssh.Failure):
            auto_ssh.write_alias(self.ctx, "bad alias", self.settings,
                                 auto_ssh.private_key_for(key))


class FakeRemote:
    last_script = ""

    def __init__(self, settings, log):
        self.settings = settings
        self.log = log
        self.closed = False
        self.posix = True
        self.powershell_called = False
        self.script_rc = 0
        self.script_out = "AUTO_SSH_RESULT=INSTALLED\nAUTO_SSH_HOME=/home/tester\n"

    def connect(self):
        self.log("[fake] connected")

    def run(self, command, timeout=20):
        return (0, "Linux\n", "") if self.posix else (1, "", "not recognized")

    def run_script(self, script, timeout=30):
        FakeRemote.last_script = script
        return self.script_rc, self.script_out, ("boom" if self.script_rc else "")

    def run_powershell(self, script, timeout=40):
        self.powershell_called = True
        FakeRemote.last_script = script
        return self.script_rc, self.script_out, ("boom" if self.script_rc else "")

    def close(self):
        self.closed = True


class ConfigureTests(TempContext):
    def setUp(self) -> None:
        super().setUp()
        self.key = self.write_key()

    def test_success_flow(self) -> None:
        remote = FakeRemote(self.settings, lambda _m: None)
        result = auto_ssh.configure(
            self.settings, self.ctx, log=lambda _m: None,
            connect_factory=lambda s, l: remote,
            verifier=lambda s, k: (True, "ok"),
        )
        self.assertEqual(result["exit_code"], auto_ssh.EXIT_OK)
        self.assertEqual(result["installed"], "INSTALLED")
        self.assertTrue(result["verified"])
        self.assertTrue(remote.closed)
        self.assertIn(f"KEY='{FAKE_KEY}'", FakeRemote.last_script)

    def test_already_present_is_ok(self) -> None:
        remote = FakeRemote(self.settings, lambda _m: None)
        remote.script_out = "AUTO_SSH_RESULT=ALREADY_PRESENT\n"
        result = auto_ssh.configure(
            self.settings, self.ctx, log=lambda _m: None,
            connect_factory=lambda s, l: remote,
            verifier=lambda s, k: (True, "ok"),
        )
        self.assertEqual(result["exit_code"], auto_ssh.EXIT_OK)
        self.assertEqual(result["installed"], "ALREADY_PRESENT")

    def test_verification_failure_returns_3(self) -> None:
        remote = FakeRemote(self.settings, lambda _m: None)
        result = auto_ssh.configure(
            self.settings, self.ctx, log=lambda _m: None,
            connect_factory=lambda s, l: remote,
            verifier=lambda s, k: (False, "Permission denied (publickey,password)"),
        )
        self.assertEqual(result["exit_code"], auto_ssh.EXIT_STILL_PASSWORD)

    def test_host_key_conflict_returns_6(self) -> None:
        remote = FakeRemote(self.settings, lambda _m: None)
        result = auto_ssh.configure(
            self.settings, self.ctx, log=lambda _m: None,
            connect_factory=lambda s, l: remote,
            verifier=lambda s, k: (False, "Host key verification failed."),
        )
        self.assertEqual(result["exit_code"], auto_ssh.EXIT_HOSTKEY)

    def test_remote_script_failure_raises_8(self) -> None:
        remote = FakeRemote(self.settings, lambda _m: None)
        remote.script_rc = 1
        with self.assertRaises(auto_ssh.Failure) as caught:
            auto_ssh.configure(
                self.settings, self.ctx, log=lambda _m: None,
                connect_factory=lambda s, l: remote,
                verifier=lambda s, k: (True, "ok"),
            )
        self.assertEqual(caught.exception.code, auto_ssh.EXIT_REMOTE)
        self.assertTrue(remote.closed)

    def test_dry_run_needs_no_password_and_no_connection(self) -> None:
        self.settings.password = ""
        self.settings.dry_run = True

        def explode(_s, _l):
            raise AssertionError("must not connect during dry run")

        result = auto_ssh.configure(self.settings, self.ctx, log=lambda _m: None,
                                    connect_factory=explode)
        self.assertEqual(result["exit_code"], auto_ssh.EXIT_OK)
        self.assertEqual(result["installed"], "")

    def test_dry_run_works_without_any_local_key(self) -> None:
        empty = auto_ssh.Context(self.tmp / "empty_ssh")
        self.settings.dry_run = True
        self.settings.password = ""
        result = auto_ssh.configure(self.settings, empty, log=lambda _m: None)
        self.assertEqual(result["exit_code"], auto_ssh.EXIT_OK)
        self.assertEqual(result["public_key"], "")

    def test_windows_remote_uses_powershell(self) -> None:
        remote = FakeRemote(self.settings, lambda _m: None)
        remote.posix = False
        remote.script_out = (
            "AUTO_SSH_RESULT=INSTALLED\n"
            "AUTO_SSH_TARGET=C:\\Users\\tester\\.ssh\\authorized_keys\n"
            "AUTO_SSH_HOME=C:\\Users\\tester\n"
            "AUTO_SSH_SSHD=Running\n"
            "AUTO_SSH_PUBKEY=default\n"
            "AUTO_SSH_NEED_ADMIN=1\n"
        )
        result = auto_ssh.configure(
            self.settings, self.ctx, log=lambda _m: None,
            connect_factory=lambda s, l: remote,
            verifier=lambda s, k: (False, "Permission denied (publickey)."),
        )
        self.assertTrue(remote.powershell_called)
        self.assertEqual(result["installed"], "INSTALLED")
        self.assertEqual(result["exit_code"], auto_ssh.EXIT_STILL_PASSWORD)
        self.assertIn("administrators_authorized_keys", FakeRemote.last_script)

    def test_mingw_shell_is_treated_as_windows(self) -> None:
        remote = FakeRemote(self.settings, lambda _m: None)
        remote.run = lambda command, timeout=20: (0, "MINGW64_NT-10.0\n", "")
        result = auto_ssh.configure(
            self.settings, self.ctx, log=lambda _m: None,
            connect_factory=lambda s, l: remote,
            verifier=lambda s, k: (True, "ok"),
        )
        self.assertEqual(result["exit_code"], auto_ssh.EXIT_OK)
        self.assertTrue(remote.powershell_called)

    def test_missing_password_is_argument_error(self) -> None:
        self.settings.password = ""
        with self.assertRaises(auto_ssh.Failure) as caught:
            auto_ssh.configure(self.settings, self.ctx, log=lambda _m: None,
                               verifier=lambda s, k: (True, "ok"))
        self.assertEqual(caught.exception.code, auto_ssh.EXIT_ARGS)


class FailureClassificationTests(unittest.TestCase):
    def test_known_kinds(self) -> None:
        self.assertEqual(auto_ssh.classify_failure("Permission denied (publickey)"), "still_password")
        self.assertEqual(auto_ssh.classify_failure("Host key verification failed."), "host_key")
        self.assertEqual(auto_ssh.classify_failure("Connection refused"), "network")
        self.assertEqual(auto_ssh.classify_failure("something odd"), "other")


class RemoteKindTests(unittest.TestCase):
    def test_linux_is_posix(self) -> None:
        self.assertEqual(auto_ssh.detect_remote_kind(0, "Linux\n"), "posix")

    def test_missing_uname_is_windows(self) -> None:
        self.assertEqual(auto_ssh.detect_remote_kind(1, ""), "windows")
        self.assertEqual(auto_ssh.detect_remote_kind(9009, ""), "windows")

    def test_git_bash_on_windows_is_windows(self) -> None:
        self.assertEqual(auto_ssh.detect_remote_kind(0, "MINGW64_NT-10.0-22621\n"), "windows")
        self.assertEqual(auto_ssh.detect_remote_kind(0, "MSYS_NT-10.0\n"), "windows")

    def test_windows_hints_mention_admin_file(self) -> None:
        hints = auto_ssh.windows_hints("Running", "default", True)
        self.assertTrue(any("administrators_authorized_keys" in hint for hint in hints))


@unittest.skipUnless(os.name == "nt" and (shutil.which("powershell") or shutil.which("pwsh")),
                     "needs Windows PowerShell")
class WindowsScriptExecutionTests(unittest.TestCase):
    """Run the generated PowerShell installer for real against a scratch profile."""

    POWERSHELL = shutil.which("powershell") or shutil.which("pwsh")

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.programdata = self.tmp / "programdata"
        self.programdata.mkdir()
        self.script = self.tmp / "install.ps1"
        self.script.write_text(auto_ssh.windows_install_script(FAKE_KEY), encoding="utf-8")
        self.user_key = self.home / ".ssh" / "authorized_keys"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_script(self):
        env = os.environ.copy()
        env["USERPROFILE"] = str(self.home)
        env["ProgramData"] = str(self.programdata)
        return subprocess.run(
            [self.POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(self.script)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=env, timeout=180,
        )

    def test_installs_utf8_without_bom_and_is_idempotent(self) -> None:
        first = self.run_script()
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("AUTO_SSH_RESULT=INSTALLED", first.stdout)
        self.assertTrue(self.user_key.is_file())
        raw = self.user_key.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        self.assertTrue(raw.startswith(FAKE_KEY.encode()))
        self.assertEqual(len([line for line in raw.decode().splitlines() if line.strip()]), 1)

        second = self.run_script()
        self.assertIn("AUTO_SSH_RESULT=ALREADY_PRESENT", second.stdout)
        self.assertEqual(len(self.user_key.read_text(encoding="utf-8").splitlines()), 1)

    def test_admin_match_uses_programdata_file(self) -> None:
        groups = subprocess.run(["whoami", "/groups"], capture_output=True)
        if b"S-1-5-32-544" not in groups.stdout:
            self.skipTest("current account is not in Administrators")
        ssh_dir = self.programdata / "ssh"
        ssh_dir.mkdir()
        (ssh_dir / "sshd_config").write_text(
            "Match Group administrators\n"
            "       AuthorizedKeysFile __PROGRAMDATA__/ssh/administrators_authorized_keys\n",
            encoding="utf-8",
        )
        proc = self.run_script()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        admin_key = ssh_dir / "administrators_authorized_keys"
        self.assertTrue(admin_key.is_file())
        self.assertIn(f"AUTO_SSH_TARGET={admin_key}", proc.stdout)
        self.assertIn(FAKE_KEY, admin_key.read_text(encoding="utf-8"))
        self.assertIn("AUTO_SSH_RESULT=INSTALLED", proc.stdout)


class OpenSSHVerifyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = auto_ssh.Settings(host="192.168.1.100", user="tester", port=2222)
        self.private = Path(r"C:\Users\tester\.ssh\id_ed25519")

    def test_command_enforces_publickey_only(self) -> None:
        captured = {}

        class Proc:
            returncode = 0
            stdout = "AUTO_SSH_OK"
            stderr = ""

        def fake_run(command, **_kwargs):
            captured["command"] = command
            return Proc()

        with mock.patch.object(auto_ssh.subprocess, "run", fake_run):
            ok, _detail = auto_ssh.verify_with_openssh(self.settings, self.private)
        self.assertTrue(ok)
        command = captured["command"]
        self.assertIn("BatchMode=yes", command)
        self.assertIn("PreferredAuthentications=publickey", command)
        self.assertIn("IdentitiesOnly=yes", command)
        self.assertIn("ConnectTimeout=10", command)
        self.assertIn(str(self.private), command)
        self.assertIn("2222", command)
        self.assertIn("tester@192.168.1.100", command)

    def test_permission_denied_is_reported(self) -> None:
        class Proc:
            returncode = 255
            stdout = ""
            stderr = "tester@192.168.1.100: Permission denied (publickey)."

        with mock.patch.object(auto_ssh.subprocess, "run", lambda *a, **k: Proc()):
            ok, detail = auto_ssh.verify_with_openssh(self.settings, self.private)
        self.assertFalse(ok)
        self.assertIn("Permission denied", detail)
        self.assertEqual(auto_ssh.classify_failure(detail), "still_password")


class CliTests(TempContext):
    def setUp(self) -> None:
        super().setUp()
        self.write_key()
        self.patch = mock.patch.object(auto_ssh.Context, "default", lambda: self.ctx)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_password_stdin_and_port_are_used(self) -> None:
        captured = {}

        def fake_configure(settings, _ctx, _log):
            captured["settings"] = settings
            return {"exit_code": 0, "public_key": "k"}

        with mock.patch.object(auto_ssh, "configure", fake_configure), \
                mock.patch.object(auto_ssh, "echo", lambda *_a, **_k: None), \
                mock.patch.object(sys, "stdin", io.StringIO("s3cret\n")):
            code = auto_ssh.run_cli(["192.168.1.100", "-u", "tester", "--password-stdin",
                                     "--port", "2200", "-y"])
        self.assertEqual(code, 0)
        self.assertEqual(captured["settings"].password, "s3cret")
        self.assertEqual(captured["settings"].port, 2200)
        self.assertTrue(captured["settings"].generate_key)  # -y implies it

    def test_missing_password_in_non_tty_is_argument_error(self) -> None:
        with mock.patch.object(sys, "stdin", io.StringIO("")):
            with self.assertRaises(auto_ssh.Failure) as caught:
                auto_ssh.run_cli(["192.168.1.100", "-u", "tester"])
        self.assertEqual(caught.exception.code, auto_ssh.EXIT_ARGS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
