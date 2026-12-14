#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""auto-ssh: point it at an IP, a username and a password, and it installs the
local public key on the remote host so that later logins need no password.

Typical use:

    python auto_ssh.py 192.168.1.100 -u root
    python auto_ssh.py -H 192.168.1.100 -u user --alias web --port 2222

The password is only used for the one-off login that copies the key. It is
never written to disk, never passed on a command line and never logged.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

VERSION = "1.0.0"

EXIT_OK = 0
EXIT_AUTH = 2          # password rejected
EXIT_STILL_PASSWORD = 3  # key installed but publickey login still refused
EXIT_NO_KEY = 4        # no usable local public key
EXIT_NETWORK = 5       # host unreachable / port closed
EXIT_HOSTKEY = 6       # host key changed
EXIT_ARGS = 7          # missing or bad arguments
EXIT_REMOTE = 8        # remote shell could not install the key

PUBLIC_KEY_CANDIDATES = ("id_ed25519.pub", "id_rsa.pub", "id_ecdsa.pub")
KEY_LINE_RE = re.compile(
    r"^(ssh-(ed25519|rsa|dss)|ecdsa-sha2-nistp(256|384|521)"
    r"|sk-ssh-ed25519@openssh\.com|sk-ecdsa-sha2-nistp256@openssh\.com)\s+\S+"
)

Echo = Callable[[str], None]


def echo(message: str = "") -> None:
    print(message, flush=True)


class Failure(Exception):
    """A user-facing error carrying the process exit code."""

    def __init__(self, code: int, message: str, detail: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail


@dataclass
class Context:
    """Filesystem locations, injectable so tests never touch the real ~/.ssh."""

    ssh_dir: Path

    @classmethod
    def default(cls) -> "Context":
        return cls(Path.home() / ".ssh")

    def ensure(self) -> None:
        self.ssh_dir.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            try:
                os.chmod(self.ssh_dir, 0o700)
            except OSError:
                pass

@dataclass
class Settings:
    host: str = ""
    user: str = ""
    port: int = 22
    password: str = ""
    key_path: str = ""
    alias: str = ""
    timeout: float = 10.0
    generate_key: bool = False
    assume_yes: bool = False
    verify: bool = True
    dry_run: bool = False
    verbose: bool = False


# --------------------------------------------------------------------------- #
# local keys
# --------------------------------------------------------------------------- #

def pick_public_key(ctx: Context, explicit: Optional[str]) -> Optional[Path]:
    """Return the public key to install, or None when the user has none yet."""
    if explicit:
        path = Path(os.path.expanduser(explicit))
        if not path.is_file() and not str(path).endswith(".pub"):
            sibling = Path(str(path) + ".pub")
            if sibling.is_file():
                path = sibling
        if not path.is_file():
            raise Failure(EXIT_NO_KEY, f"公钥文件不存在: {path}")
        return path
    for name in PUBLIC_KEY_CANDIDATES:
        candidate = ctx.ssh_dir / name
        if candidate.is_file():
            return candidate
    return None


def read_public_key(path: Path) -> str:
    """Read and validate one public key line. Rejects anything shell-unsafe."""
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise Failure(EXIT_NO_KEY, f"公钥不是文本文件: {path}")
    except OSError as exc:
        raise Failure(EXIT_NO_KEY, f"读不到公钥: {path}", str(exc))

    first = ""
    for line in text.splitlines():
        line = line.strip()
        if line:
            first = line
            break
    if not first:
        raise Failure(EXIT_NO_KEY, f"公钥文件是空的: {path}")
    if not KEY_LINE_RE.match(first):
        raise Failure(EXIT_NO_KEY, f"看起来不是 OpenSSH 公钥: {path}")
    if "'" in first or "\x00" in first:
        raise Failure(EXIT_NO_KEY, "公钥内容含有不支持的字符（单引号），请用 ssh-keygen -C '' 重新生成注释")
    return first


def private_key_for(public_key: Path) -> Path:
    return Path(str(public_key)[:-4]) if str(public_key).endswith(".pub") else public_key


def key_has_passphrase(private_key: Path) -> Optional[bool]:
    """True/False when ssh-keygen can tell, None when unavailable."""
    keygen = shutil.which("ssh-keygen")
    if not keygen or not private_key.is_file():
        return None
    try:
        proc = subprocess.run(
            [keygen, "-y", "-P", "", "-f", str(private_key)],
            capture_output=True, text=True, timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.returncode != 0


def generate_keypair(ctx: Context, log: Echo) -> Path:
    ctx.ensure()
    keygen = shutil.which("ssh-keygen")
    comment = f"{getpass.getuser()}@{socket.gethostname()}-auto-ssh"
    if keygen:
        target = ctx.ssh_dir / "id_ed25519"
        if target.exists() or (ctx.ssh_dir / "id_ed25519.pub").exists():
            raise Failure(EXIT_NO_KEY, f"密钥已存在但公钥不可用: {target}",
                          "请检查该文件，或先用 ssh-keygen -y -f 私钥 重新导出公钥")
        log(f"[..] 生成新的 ed25519 密钥: {target}")
        try:
            proc = subprocess.run(
                [keygen, "-t", "ed25519", "-N", "", "-C", comment, "-f", str(target)],
                capture_output=True, text=True, timeout=30,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise Failure(EXIT_NO_KEY, "ssh-keygen 执行失败", str(exc))
        if proc.returncode != 0:
            raise Failure(EXIT_NO_KEY, "ssh-keygen 生成密钥失败", (proc.stderr or proc.stdout).strip())
        pub = Path(str(target) + ".pub")
        if not pub.is_file():
            raise Failure(EXIT_NO_KEY, "ssh-keygen 没有生成公钥文件", str(pub))
        return pub
    return _generate_with_paramiko(ctx, comment, log)


def _generate_with_paramiko(ctx: Context, comment: str, log: Echo) -> Path:
    """Fallback for machines without the OpenSSH client installed."""
    try:
        import paramiko
    except ImportError:
        raise Failure(EXIT_NO_KEY, "本机既没有 ssh-keygen 也没有 paramiko，无法生成密钥",
                      "安装 OpenSSH 客户端后重试")
    target = ctx.ssh_dir / "id_rsa"
    if target.exists() or (ctx.ssh_dir / "id_rsa.pub").exists():
        raise Failure(EXIT_NO_KEY, f"密钥已存在但公钥不可用: {target}",
                      "请检查该文件，或先用 ssh-keygen -y -f 私钥 重新导出公钥")
    log(f"[..] 未找到 ssh-keygen，改用 paramiko 生成 3072 位 RSA 密钥: {target}")
    try:
        key = paramiko.RSAKey.generate(3072)
        key.write_private_key_file(str(target))
    except Exception as exc:
        raise Failure(EXIT_NO_KEY, "生成 RSA 密钥失败", str(exc))
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    public = f"{key.get_name()} {key.get_base64()} {comment}"
    pub_path = ctx.ssh_dir / "id_rsa.pub"
    try:
        pub_path.write_text(public + "\n", encoding="utf-8")
    except OSError as exc:
        raise Failure(EXIT_NO_KEY, f"写入公钥失败: {pub_path}", str(exc))
    return pub_path


# --------------------------------------------------------------------------- #
# remote commands
# --------------------------------------------------------------------------- #

def posix_install_script(key: str) -> str:
    """Shell script (fed to `sh -s`) that appends the key idempotently."""
    return f"""set -e
umask 077
d="${{HOME:-$HOME}}/.ssh"
f="$d/authorized_keys"
mkdir -p "$d"
chmod 700 "$d" 2>/dev/null || true
touch "$f"
chmod 600 "$f" 2>/dev/null || true
KEY='{key}'
if grep -qxF "$KEY" "$f" 2>/dev/null; then
  printf 'AUTO_SSH_RESULT=ALREADY_PRESENT\\n'
else
  if [ -s "$f" ]; then
    last=$(tail -c 1 "$f" 2>/dev/null | od -An -tx1 2>/dev/null | tr -d ' \\n' || true)
    if [ "$last" != "0a" ]; then printf '\\n' >> "$f"; fi
  fi
  printf '%s\\n' "$KEY" >> "$f"
  printf 'AUTO_SSH_RESULT=INSTALLED\\n'
fi
(command -v restorecon >/dev/null 2>&1 && restorecon -R "$d" >/dev/null 2>&1) || true
printf 'AUTO_SSH_HOME=%s\\n' "$HOME"
"""


def windows_install_script(key: str) -> str:
    """PowerShell script for a Windows OpenSSH server.

    Two files matter on Windows: the normal per-user authorized_keys, and
    %ProgramData%\\ssh\\administrators_authorized_keys, which the stock
    sshd_config uses for members of the Administrators group.
    """
    return f"""[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ProgressPreference = 'SilentlyContinue'
$ErrorActionPreference = 'Stop'
$key = '{key}'
$userFile = Join-Path $env:USERPROFILE '.ssh\\authorized_keys'
$sshDir = Join-Path $env:ProgramData 'ssh'
$adminFile = Join-Path $sshDir 'administrators_authorized_keys'
$cfg = Join-Path $sshDir 'sshd_config'

$isAdmin = $false
try {{ $isAdmin = [bool](& whoami /groups 2>$null | Select-String -SimpleMatch 'S-1-5-32-544') }} catch {{ }}

$matchAdmin = $false
if (Test-Path -LiteralPath $cfg) {{
  try {{ $matchAdmin = [bool](([IO.File]::ReadAllText($cfg)) -match '(?im)^\\s*Match\\s+Group\\s+administrators\\s*$') }} catch {{ }}
}}

function Add-KeyLine([string]$path) {{
  $dir = Split-Path -Parent $path
  if (-not (Test-Path -LiteralPath $dir)) {{ New-Item -ItemType Directory -Force -Path $dir | Out-Null }}
  $present = $false
  if (Test-Path -LiteralPath $path) {{
    foreach ($line in @(Get-Content -LiteralPath $path -ErrorAction SilentlyContinue)) {{
      if ($line.Trim() -eq $key) {{ $present = $true; break }}
    }}
  }}
  if ($present) {{ return 'ALREADY_PRESENT' }}
  $text = ''
  if (Test-Path -LiteralPath $path) {{ $text = [IO.File]::ReadAllText($path) }}
  if ($text.Length -gt 0 -and -not $text.EndsWith("`n")) {{ $text = $text + "`n" }}
  [IO.File]::WriteAllText($path, $text + $key + "`n", (New-Object System.Text.ASCIIEncoding))
  return 'INSTALLED'
}}

function Lock-File([string]$path) {{
  try {{
    $me = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    & icacls $path /inheritance:r /grant:r ("{{0}}:F" -f $me) '*S-1-5-18:F' '*S-1-5-32-544:F' | Out-Null
  }} catch {{ }}
}}

$userResult = Add-KeyLine $userFile
Lock-File $userFile
$target = $userFile
$needAdmin = $false
if ($isAdmin -and $matchAdmin) {{
  try {{
    $userResult = Add-KeyLine $adminFile
    Lock-File $adminFile
    $target = $adminFile
  }} catch {{
    $needAdmin = $true
  }}
}}

$sshdStatus = 'unknown'
try {{ $sshdStatus = (Get-Service sshd -ErrorAction Stop).Status.ToString() }} catch {{ $sshdStatus = 'not-installed' }}
$pubkey = 'default'
if (Test-Path -LiteralPath $cfg) {{
  try {{ if (([IO.File]::ReadAllText($cfg)) -match '(?im)^\\s*PubkeyAuthentication\\s+no\\s*$') {{ $pubkey = 'disabled' }} }} catch {{ }}
}}
Write-Output ("AUTO_SSH_RESULT=" + $userResult)
Write-Output ("AUTO_SSH_TARGET=" + $target)
Write-Output ("AUTO_SSH_HOME=" + $env:USERPROFILE)
Write-Output ("AUTO_SSH_SSHD=" + $sshdStatus)
Write-Output ("AUTO_SSH_PUBKEY=" + $pubkey)
if ($needAdmin) {{ Write-Output 'AUTO_SSH_NEED_ADMIN=1' }}
"""


def parse_install_output(output: str) -> str:
    match = re.search(r"AUTO_SSH_RESULT=(INSTALLED|ALREADY_PRESENT)", output)
    return match.group(1) if match else ""


WINDOWS_SHELL_RE = re.compile(r"MINGW|MSYS|CYGWIN|UCRT64", re.I)


def detect_remote_kind(returncode: int, uname_output: str) -> str:
    """Classify the remote host behind an SSH session as 'windows' or 'posix'."""
    if returncode != 0 or not uname_output.strip():
        return "windows"
    if WINDOWS_SHELL_RE.search(uname_output):
        return "windows"
    return "posix"


def parse_marker(output: str, name: str) -> str:
    match = re.search(rf"^{re.escape(name)}=(.+)$", output, re.M)
    return match.group(1).strip() if match else ""


def windows_hints(sshd_status: str, pubkey: str, need_admin: bool) -> list[str]:
    hints: list[str] = []
    if need_admin:
        hints.append("管理员账号：公钥必须写进 C:\\ProgramData\\ssh\\administrators_authorized_keys")
        hints.append("做到那台 Windows 上用管理员 PowerShell 追加，然后重试")
    if sshd_status in ("", "unknown", "not-installed"):
        hints.append("没有检测到 sshd 服务：先安装 OpenSSH Server（设置 → 可选功能）")
    elif sshd_status.lower() != "running":
        hints.append(f"sshd 服务状态是 {sshd_status}，需要启动并设为自动")
    if pubkey == "disabled":
        hints.append("sshd_config 里 PubkeyAuthentication 被设成了 no")
    if not hints:
        hints.append("检查 C:\\ProgramData\\ssh\\sshd_config 与 authorized_keys 的 ACL")
    return hints


class ParamikoRemote:
    """One-shot password login, used only to install the public key."""

    def __init__(self, settings: Settings, log: Echo = echo):
        self.settings = settings
        self.log = log
        self.client = None
        self.fingerprint = ""

    def connect(self) -> None:
        try:
            import paramiko
        except ImportError:
            raise Failure(EXIT_ARGS, "缺少 paramiko 依赖", "运行: python -m pip install paramiko")

        client = paramiko.SSHClient()
        try:
            client.load_system_host_keys()
        except Exception:
            pass
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        self.log(f"[..] 用密码登录 {self.settings.user}@{self.settings.host}:{self.settings.port} ...")
        started = time.time()
        try:
            client.connect(
                self.settings.host,
                port=self.settings.port,
                username=self.settings.user,
                password=self.settings.password,
                timeout=self.settings.timeout,
                banner_timeout=self.settings.timeout,
                auth_timeout=self.settings.timeout,
                allow_agent=False,
                look_for_keys=False,
            )
        except paramiko.AuthenticationException as exc:
            raise Failure(
                EXIT_AUTH,
                f"密码登录被拒绝: {self.settings.user}@{self.settings.host}:{self.settings.port}",
                str(exc),
            )
        except paramiko.BadHostKeyException as exc:
            raise Failure(EXIT_HOSTKEY, "远端主机密钥与本机记录不一致", str(exc))
        except (socket.timeout, TimeoutError) as exc:
            raise Failure(EXIT_NETWORK, f"连接超时: {self.settings.host}:{self.settings.port}", str(exc))
        except OSError as exc:
            raise Failure(EXIT_NETWORK, f"无法连接 {self.settings.host}:{self.settings.port}", str(exc))
        except paramiko.SSHException as exc:
            text = str(exc)
            if "banner" in text.lower() or "Unable to connect" in text:
                raise Failure(EXIT_NETWORK, f"SSH 握手失败: {text}", "")
            raise Failure(EXIT_NETWORK, f"SSH 连接失败: {text}", "")

        self.client = client
        try:
            key = client.get_transport().get_remote_server_key()
            if hasattr(key, "asbytes"):
                digest = hashlib.sha256(key.asbytes()).digest()
                self.fingerprint = "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")
            else:
                self.fingerprint = str(key.get_fingerprint())
        except Exception:
            self.fingerprint = ""
        elapsed = time.time() - started
        self.log(f"[OK] 密码登录成功（{elapsed:.1f}s）"
                 + (f"，主机指纹 {self.fingerprint}" if self.fingerprint else ""))

    def run(self, command: str, timeout: float = 20) -> tuple[int, str, str]:
        if self.client is None:
            raise Failure(EXIT_NETWORK, "尚未建立 SSH 连接")
        try:
            _, stdout, stderr = self.client.exec_command(command, timeout=timeout)
            out = stdout.read().decode("utf-8", "replace")
            err = stderr.read().decode("utf-8", "replace")
            code = stdout.channel.recv_exit_status()
        except Exception as exc:
            raise Failure(EXIT_NETWORK, f"远端命令执行失败: {exc}", "")
        if self.settings.verbose and code != 0:
            self.log(f"[debug] command failed ({code}): {command}")
            self.log(f"[debug] stderr: {err.strip()[:800]}")
        return code, out, err

    def run_script(self, script: str, timeout: float = 30) -> tuple[int, str, str]:
        if self.client is None:
            raise Failure(EXIT_NETWORK, "尚未建立 SSH 连接")
        try:
            stdin, stdout, stderr = self.client.exec_command("sh -s", timeout=timeout)
            stdin.write(script)
            stdin.flush()
            stdin.channel.shutdown_write()
            out = stdout.read().decode("utf-8", "replace")
            err = stderr.read().decode("utf-8", "replace")
            code = stdout.channel.recv_exit_status()
        except Exception as exc:
            raise Failure(EXIT_REMOTE, f"远端脚本执行失败: {exc}", "")
        if self.settings.verbose and code != 0:
            self.log(f"[debug] script stderr: {err.strip()[:800]}")
        return code, out, err

    def run_powershell(self, script: str, timeout: float = 40) -> tuple[int, str, str]:
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        return self.run(f"powershell -NoProfile -NonInteractive -EncodedCommand {encoded}", timeout)

    def close(self) -> None:
        if self.client is not None:
            try:
                self.client.close()
            except Exception:
                pass
            self.client = None


# --------------------------------------------------------------------------- #
# verification
# --------------------------------------------------------------------------- #

def verify_with_openssh(settings: Settings, private_key: Path) -> Optional[tuple[bool, str]]:
    """Verify with the real local ssh in BatchMode so no password can sneak in."""
    ssh = shutil.which("ssh")
    if not ssh:
        return None
    command = [
        ssh,
        "-o", "BatchMode=yes",
        "-o", "PreferredAuthentications=publickey",
        "-o", "IdentitiesOnly=yes",
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", f"ConnectTimeout={int(settings.timeout)}",
        "-i", str(private_key),
        "-p", str(settings.port),
        f"{settings.user}@{settings.host}",
        "echo AUTO_SSH_OK",
    ]
    try:
        proc = subprocess.run(command, capture_output=True, text=True,
                              timeout=settings.timeout + 20)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"本机 ssh 执行失败: {exc}"
    if proc.returncode == 0 and "AUTO_SSH_OK" in proc.stdout:
        return True, "本机 ssh 只用公钥即登录成功"
    return False, (proc.stderr or proc.stdout).strip() or f"ssh 退出码 {proc.returncode}"


def verify_with_paramiko(settings: Settings, private_key: Path) -> tuple[bool, str]:
    try:
        import paramiko
    except ImportError:
        return False, "缺少 paramiko 依赖，跳过公钥验证"
    pkey = None
    last_error = ""
    for key_type in (paramiko.Ed25519Key, paramiko.RSAKey, paramiko.ECDSAKey):
        try:
            pkey = key_type.from_private_key_file(str(private_key))
            break
        except paramiko.PasswordRequiredException:
            return False, "私钥带口令，BatchMode 无法验证；请先 ssh-add 或生成无口令密钥"
        except Exception as exc:  # wrong key type for this file
            last_error = str(exc)
            continue
    if pkey is None:
        return False, f"无法读取私钥 {private_key}: {last_error}"
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(
            settings.host, port=settings.port, username=settings.user,
            pkey=pkey, allow_agent=False, look_for_keys=False,
            timeout=settings.timeout, banner_timeout=settings.timeout,
        )
        return True, "仅用私钥连接成功"
    except paramiko.AuthenticationException:
        return False, "远端仍要求密码，说明公钥未被接受"
    except Exception as exc:
        return False, f"公钥验证失败: {exc}"
    finally:
        client.close()


def classify_failure(detail: str) -> str:
    text = detail.lower()
    if "host key verification failed" in text or "identification has changed" in text:
        return "host_key"
    if "permission denied" in text:
        return "still_password"
    if "connection refused" in text or "timed out" in text or "no route" in text:
        return "network"
    return "other"


# --------------------------------------------------------------------------- #
# ssh config
# --------------------------------------------------------------------------- #

def render_alias_block(alias: str, settings: Settings, identity: Path) -> str:
    lines = [
        f"Host {alias}",
        f"    HostName {settings.host}",
        f"    User {settings.user}",
    ]
    if settings.port != 22:
        lines.append(f"    Port {settings.port}")
    identity_text = f'"{identity}"' if " " in str(identity) else str(identity)
    lines += [f"    IdentityFile {identity_text}", "    IdentitiesOnly yes"]
    return "\n".join(lines) + "\n"


def alias_exists(config_text: str, alias: str) -> bool:
    pattern = re.compile(rf"(?im)^[ \t]*Host[ \t]+{re.escape(alias)}[ \t]*$")
    return bool(pattern.search(config_text))


def write_alias(ctx: Context, alias: str, settings: Settings, identity: Path) -> bool:
    """Append an ssh_config Host block. Returns True when written."""
    if not alias or not re.match(r"^[A-Za-z0-9._@-]+$", alias):
        raise Failure(EXIT_ARGS, f"别名不合法: {alias!r}", "只允许字母、数字、点、下划线、@ 和连字符")
    ctx.ensure()
    config = ctx.ssh_dir / "config"
    text = ""
    if config.is_file():
        text = config.read_text(encoding="utf-8", errors="replace")
    if alias_exists(text, alias):
        return False
    block = render_alias_block(alias, settings, identity)
    with open(config, "a", encoding="utf-8", newline="\n") as handle:
        if text and not text.endswith("\n"):
            handle.write("\n")
        handle.write(block)
    if os.name != "nt":
        try:
            os.chmod(config, 0o600)
        except OSError:
            pass
    return True


# --------------------------------------------------------------------------- #
# orchestration
# --------------------------------------------------------------------------- #

def describe_plan(settings: Settings, public_key: Optional[Path]) -> str:
    target = f"{settings.user}@{settings.host}:{settings.port}"
    key_desc = str(public_key) if public_key else "（本机尚无公钥，将自动生成 ed25519）"
    lines = [
        f"目标主机      : {target}",
        f"要安装的公钥  : {key_desc}",
        f"远端落点      : ~/.ssh/authorized_keys (700 / 600, 追加, 去重)",
        f"安装后验证    : {'本机 ssh -o BatchMode=yes 复验' if settings.verify else '跳过'}",
    ]
    if settings.alias:
        lines.append(f"写入 SSH 别名 : Host {settings.alias}")
    return "\n".join(lines)


def configure(
    settings: Settings,
    ctx: Optional[Context] = None,
    log: Echo = echo,
    connect_factory: Optional[Callable[[Settings, Echo], ParamikoRemote]] = None,
    verifier: Optional[Callable[[Settings, Path], tuple[bool, str]]] = None,
) -> dict:
    ctx = ctx or Context.default()
    result = {
        "host": settings.host,
        "user": settings.user,
        "port": settings.port,
        "public_key": "",
        "installed": "",
        "verified": None,
        "alias": "",
        "exit_code": EXIT_OK,
    }

    if not settings.host or not settings.user:
        raise Failure(EXIT_ARGS, "缺少远端地址或用户名")

    ctx.ensure()
    public_key = pick_public_key(ctx, settings.key_path or None)
    if public_key is None and not settings.dry_run:
        raise Failure(EXIT_NO_KEY, "本机没有可用的 SSH 公钥",
                      "生成方式: ssh-keygen -t ed25519 -N \"\"")
    if public_key is not None:
        key_text = read_public_key(public_key)
        private_key = private_key_for(public_key)
        result["public_key"] = str(public_key)
        log(f"[OK] 使用公钥: {public_key}")
    else:
        key_text = ""
        private_key = ctx.ssh_dir / "id_ed25519"

    if settings.dry_run:
        log("[dry-run] 不会连接远端，只展示计划：")
        for line in describe_plan(settings, public_key).splitlines():
            log("         " + line)
        return result

    if not settings.password:
        raise Failure(EXIT_ARGS, "缺少密码", "交互式运行会提示输入，脚本里可用 --password-stdin")
    if key_has_passphrase(private_key):
        log("[!] 私钥带口令：本机 ssh BatchMode 验证会失败，配置本身仍然有效")
        log("    建议: ssh-add 私钥 或 ssh-keygen -p -f 私钥 去掉口令")

    factory = connect_factory or ParamikoRemote
    remote = factory(settings, log)
    remote.connect()
    try:
        home = ""
        rc, out, _ = remote.run("uname -s")
        kind = detect_remote_kind(rc, out)
        if kind == "windows":
            log("[..] 远端是 Windows，通过 PowerShell 安装公钥 ...")
            rc, out, err = remote.run_powershell(windows_install_script(key_text), timeout=60)
        else:
            rc, out, err = remote.run_script(posix_install_script(key_text))
        if rc != 0:
            raise Failure(EXIT_REMOTE, "远端写入 authorized_keys 失败",
                          (err or out).strip() or f"脚本退出码 {rc}")
        status = parse_install_output(out)
        if status not in ("INSTALLED", "ALREADY_PRESENT"):
            raise Failure(EXIT_REMOTE, "远端脚本没有返回预期结果", (out + err).strip())
        home = parse_marker(out, "AUTO_SSH_HOME")
        target = parse_marker(out, "AUTO_SSH_TARGET")
        if not target:
            target = (f"{home}\\.ssh\\authorized_keys" if kind == "windows"
                      else f"{home}/.ssh/authorized_keys")
        sshd_status = parse_marker(out, "AUTO_SSH_SSHD")
        pubkey = parse_marker(out, "AUTO_SSH_PUBKEY")
        need_admin = "AUTO_SSH_NEED_ADMIN=1" in out
        result["installed"] = status
        if status == "INSTALLED":
            log(f"[OK] 已写入公钥: {target}")
        else:
            log(f"[OK] 公钥已存在，跳过追加: {target}")
        if need_admin:
            log("[!] 远端账号属于 Administrators，sshd 读的是 administrators_authorized_keys；")
            log("    当前 SSH 会话没有写它的权限。请在那台 Windows 上用管理员 PowerShell 执行：")
            log('    Add-Content -LiteralPath "C:\\ProgramData\\ssh\\administrators_authorized_keys" '
                '-Value "<本机 ~/.ssh/id_ed25519.pub 的内容>"')

        if settings.verify:
            log("[..] 用本机 ssh 以 BatchMode 复验（只允许 publickey）...")
            check = verifier or (lambda s, k: verify_with_openssh(s, k)
                                 or verify_with_paramiko(s, k))
            ok, detail = check(settings, private_key)
            result["verified"] = ok
            if ok:
                log(f"[OK] 免密登录验证通过: {detail}")
            else:
                result["exit_code"] = EXIT_STILL_PASSWORD
                log(f"[!] 免密验证失败: {detail}")
                reason = classify_failure(detail)
                if reason == "host_key":
                    log("    原因: 本机 known_hosts 里该主机的密钥变了，先清理再连")
                    result["exit_code"] = EXIT_HOSTKEY
                elif reason == "network":
                    log("    原因: 本机连不上远端，检查网络/端口/防火墙")
                    result["exit_code"] = EXIT_NETWORK
                else:
                    log("    常见原因: 远端 ~ 或 ~/.ssh 权限过宽、authorized_keys 权限不是 600、")
                    log("    SELinux 标签不对（sudo restorecon -R ~/.ssh）、sshd 关了 PubkeyAuthentication")
                    if kind == "windows":
                        for line in windows_hints(sshd_status, pubkey, need_admin):
                            log("    > " + line)
                    else:
                        for line in sshd_diag(remote):
                            log("    > " + line)

        if settings.alias:
            if write_alias(ctx, settings.alias, settings, private_key):
                log(f"[OK] 已写入 SSH 别名: ssh {settings.alias}")
                result["alias"] = settings.alias
            else:
                log(f"[!] ~/.ssh/config 里已有 Host {settings.alias}，未修改")
    finally:
        remote.close()

    return result


def sshd_diag(remote: ParamikoRemote) -> list[str]:
    """Best-effort permission/sshd hints, reusing the already-open connection."""
    command = (
        'for f in "$HOME" "$HOME/.ssh" "$HOME/.ssh/authorized_keys"; do '
        'ls -ld "$f" 2>/dev/null; done; '
        "grep -RisE '^[[:space:]]*PubkeyAuthentication' "
        "/etc/ssh/sshd_config /etc/ssh/sshd_config.d 2>/dev/null | tail -5"
    )
    try:
        _, text, _ = remote.run(command, timeout=15)
    except Failure:
        return []
    hints: list[str] = []
    config_rows: list[str] = []
    for raw in text.splitlines():
        row = raw.strip()
        if not row:
            continue
        if row[0] in "d-l" and len(row) > 10:
            mode = row[:10]
            if mode[5] == "w" or mode[8] == "w":
                hints.append(f"权限过宽，sshd 会拒绝公钥: {row}")
            else:
                hints.append(f"权限: {row}")
        elif "pubkeyauthentication" in row.lower():
            config_rows.append(row)
    if not config_rows:
        hints.append("sshd 未显式配置 PubkeyAuthentication（默认 yes）")
    for row in config_rows:
        if row.lower().rstrip().endswith(" no"):
            hints.append("sshd 显式关闭了 PubkeyAuthentication，需要改成 yes 并重启 sshd")
        else:
            hints.append(f"配置: {row}")
    if not hints:
        hints.append("未能读取远端诊断信息")
    return hints


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="auto-ssh",
        description="输入 IP、用户名、密码，自动把本机公钥装到远端，实现 SSH 免密登录。",
    )
    parser.add_argument("host", nargs="?", help="远端 IP 或域名")
    parser.add_argument("-H", "--host", dest="host_opt", help="远端 IP 或域名（同位置参数）")
    parser.add_argument("-u", "--user", help="登录用户名（默认当前用户名）")
    parser.add_argument("-p", "--port", type=int, default=22, help="SSH 端口，默认 22")
    parser.add_argument("--password", help="登录密码（不推荐：会留在命令历史里）")
    parser.add_argument("--password-stdin", action="store_true", help="从标准输入读取一行密码")
    parser.add_argument("-i", "--key", dest="key_path", help="指定要安装的公钥文件（.pub）")
    parser.add_argument("--alias", help="同时写入 ~/.ssh/config，生成 Host 别名")
    parser.add_argument("--timeout", type=float, default=10.0, help="连接超时秒数，默认 10")
    parser.add_argument("--generate-key", action="store_true", help="本机没有公钥时自动生成 ed25519")
    parser.add_argument("-y", "--yes", action="store_true",
                        help="自动确认（没有公钥时也自动生成）")
    parser.add_argument("--no-verify", action="store_true", help="安装后不做 BatchMode 复验")
    parser.add_argument("--dry-run", action="store_true", help="只展示计划，不连接远端")
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--version", action="version", version=f"auto-ssh {VERSION}")
    return parser


def ask_yes_no(question: str) -> bool:
    try:
        answer = input(question).strip().lower()
    except EOFError:
        return False
    return answer in ("", "y", "yes", "是")


def prompt(label: str) -> str:
    try:
        return input(label).strip()
    except EOFError:
        return ""


def print_summary(settings: Settings, result: dict) -> None:
    target = f"{settings.user}@{settings.host}"
    port_part = "" if settings.port == 22 else f" -p {settings.port}"
    echo()
    echo("=" * 62)
    if result.get("exit_code") == EXIT_OK:
        echo(" 免密登录配置成功")
    else:
        echo(" 公钥已写入，但免密验证未通过（见上）")
    echo(f" 直接登录: ssh{port_part} {target}")
    if settings.alias:
        echo(f" 别名登录: ssh {settings.alias}")
    echo(f" 公钥文件: {result.get('public_key', '')}")
    echo(" 本机私钥请勿外传；密码仅用于本次一次性登录，未落盘")
    echo("=" * 62)


def run_cli(argv=None) -> int:
    args = build_parser().parse_args(argv)

    host = args.host_opt or args.host or ""
    if not host:
        host = prompt("远端 IP 或域名: ")
    if not host:
        raise Failure(EXIT_ARGS, "没有提供远端 IP 或域名")

    user = args.user or prompt(f"{host} 的登录用户名: ")
    if not user:
        raise Failure(EXIT_ARGS, "没有提供用户名")

    settings = Settings(
        host=host,
        user=user,
        port=args.port,
        key_path=args.key_path or "",
        alias=args.alias or "",
        timeout=args.timeout,
        generate_key=args.generate_key or args.yes,
        assume_yes=args.yes,
        verify=not args.no_verify,
        dry_run=args.dry_run,
        verbose=args.verbose,
    )

    if args.password_stdin:
        settings.password = sys.stdin.readline().rstrip("\r\n")
    elif args.password:
        settings.password = args.password
        echo("[!] 通过命令行传密码不安全，建议改用 --password-stdin 或交互输入")
    elif not args.dry_run:
        if not sys.stdin.isatty():
            raise Failure(EXIT_ARGS, "非交互环境缺少密码", "用 --password-stdin 提供密码")
        settings.password = getpass.getpass(f"{user}@{host} 的登录密码（不回显）: ")

    ctx = Context.default()
    if not settings.dry_run and pick_public_key(ctx, settings.key_path or None) is None:
        if settings.generate_key or (sys.stdin.isatty() and ask_yes_no(
                "本机还没有 SSH 公钥，现在生成一把 ed25519 密钥吗？[Y/n] ")):
            settings.key_path = str(generate_keypair(ctx, echo))
        else:
            raise Failure(EXIT_NO_KEY, "本机没有可用的 SSH 公钥",
                          "运行 ssh-keygen -t ed25519 生成，或加 --generate-key 自动生成")

    result = configure(settings, ctx, echo)
    if not settings.dry_run:
        print_summary(settings, result)
    return int(result.get("exit_code", EXIT_OK))


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass
    try:
        return run_cli(argv)
    except Failure as exc:
        echo()
        echo(f"[X] {exc.message}")
        if exc.detail:
            echo(f"    {exc.detail}")
        return exc.code
    except KeyboardInterrupt:
        echo("\n[X] 已取消")
        return 130


if __name__ == "__main__":
    sys.exit(main())
