# auto-ssh

<p align="center">
  <img src="https://img.shields.io/github/v/release/xbbkok/auto-ssh?label=release&color=2ea043" alt="release">
  <img src="https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0078d6" alt="platform">
  <img src="https://img.shields.io/badge/python-3.9%2B-3776ab" alt="python">
</p>

<p align="center">
  <b>输入 IP、用户名、密码，一键配置 SSH 免密登录。</b><br>
  Point it at an IP, a username and a password — it installs your local public key on the remote<br>
  host, so <code>ssh</code> stops asking for a password.
</p>

```text
① 密码登录一次  ──▶  ② 去重追加公钥并修权限  ──▶  ③ 只用公钥复验（BatchMode）
   一次性，不落盘         只追加，不改已有行            通过即代表免密成立
```

[中文文档](#中文文档) · [English](#english)

---

## 中文文档

### 简介

给定远端 IP、用户名和密码，auto-ssh 会用密码登录一次，把本机公钥追加到远端的
`authorized_keys`，然后用本机 `ssh -o BatchMode=yes -o PreferredAuthentications=publickey`
做一次「只允许公钥」的复验。复验通过，就说明从此登录不再需要密码。

密码只用于这一次登录：不写文件、不进命令行参数、不进日志。安装完成后，
DSH / 终端 / 其它工具都不再需要保存这个密码。

本机支持 Windows 10/11 64 位（单文件 exe 免安装）；也可以直接用源码在任意有
Python 3.9+ 的系统上运行。远端支持 **Linux、macOS、Windows（OpenSSH Server）**。

### 特性

- **一条命令 / 一个窗口**：填 IP、用户名、密码即可，其余自动完成。
- **幂等**：重复执行不会重复追加公钥，也绝不删除或改写 `authorized_keys` 里已有的行。
- **自动选密钥**：优先 `id_ed25519.pub`，其次 `id_rsa.pub`；本机没有公钥时询问是否生成。
  连 `ssh-keygen` 都没有的机器（少见）会用 paramiko 生成 3072 位 RSA。
- **Linux / macOS**：`umask 077`、`~/.ssh` 700、`authorized_keys` 600，有 SELinux 自动
  `restorecon -R ~/.ssh`。
- **Windows**：普通账号写 `%USERPROFILE%\.ssh\authorized_keys`；管理员账号按 sshd 默认的
  `Match Group administrators` 规则改写 `C:\ProgramData\ssh\administrators_authorized_keys`；
  两种情况都用 `icacls` 去掉继承、只留本人 / SYSTEM / Administrators。
- **只认公钥的复验**：`BatchMode=yes` + `PreferredAuthentications=publickey`，
  能过就证明真的没用密码。失败时会打印远端权限、sshd 服务、`PubkeyAuthentication` 等诊断。
- **双入口**：图形窗口和命令行在同一个 exe 里；无参数开窗口，带参数走命令行。
- **可选别名**：`--alias web` 会写一条 `~/.ssh/config` 记录，之后 `ssh web` 直达。
- **安全**：密码只在内存和一次 SSH 握手；主机指纹会显示；已有 `known_hosts` 记录会被校验。
- **退出码**：0/2/3/4/5/6/7/8，脚本和自动化可以直接按码判断结果。

### 下载

[**Releases**](https://github.com/xbbkok/auto-ssh/releases/latest) 页有两个文件（仓库源码里
不包含编译产物）：

| 文件 | 说明 |
| --- | --- |
| `auto-ssh-1.0.0-setup.exe` | 安装版（推荐）：当前用户安装，开始菜单、可选桌面快捷方式与 PATH |
| `auto-ssh.exe` | 免安装单文件：复制到任意位置双击运行，不写注册表、不装服务 |

系统要求：**Windows 10 / 11 64 位**。exe 内置 Python 和 paramiko，目标机器不需要装任何运行时。

### 快速开始

#### 方式一：安装版（推荐）

1. 下载并双击 `auto-ssh-1.0.0-setup.exe`；
2. 选择安装位置（默认 `%LOCALAPPDATA%\Programs\auto-ssh`，不需要管理员权限）；
3. 可选勾选「桌面快捷方式」「加入 PATH」（默认勾选 PATH，装完任意终端可直接 `auto-ssh`）；
4. 开始菜单出现「SSH 免密配置工具」和「SSH 免密配置工具（命令行）」；
5. 卸载：设置 → 应用 → `SSH 免密配置工具`，或开始菜单里的「卸载 auto-ssh」。
   卸载只删程序，**不会动你的 `~/.ssh`**。

#### 方式二：免安装版

把 `auto-ssh.exe` 复制到任意目录，双击打开窗口；或从终端带参数调用。

#### 方式三：从源码运行

```powershell
python -m pip install -r requirements.txt
python auto_ssh.py 192.168.1.100 -u root
```

窗口版双击 `auto_ssh_gui.pyw`；也可以双击 `auto-ssh.cmd` 按提示输入。

### 使用

窗口版：填远端 IP / 域名、用户名、端口（默认 22）、密码，可选 SSH 别名，点「开始配置」。
窗口里会实时打印每一步；成功后密码框自动清空。

命令行：

```powershell
# 交互输入密码（不回显）
auto-ssh 192.168.1.100 -u root

# 非 22 端口，并写一个 ssh 别名
auto-ssh 192.168.1.100 -u user -p 2222 --alias web

# 脚本里用：密码从标准输入读，不经过命令行
"你的密码" | auto-ssh -H 192.168.1.100 -u user --password-stdin

# 只想看看会做什么，不连接
auto-ssh 192.168.1.100 -u user --dry-run
```

装好之后：

```powershell
ssh user@192.168.1.100    # 直接登录
ssh web                   # 如果用了 --alias
```

exe 的入口规则：

| 启动方式 | 行为 |
| --- | --- |
| 双击 / 不带任何参数 | 打开图形窗口 |
| 带参数 | 命令行模式，与 `auto_ssh.py` 一致 |
| `auto-ssh.exe --gui` | 强制窗口 |
| `auto-ssh.exe --cli` | 强制命令行 |

### 参数

| 参数 | 说明 |
| --- | --- |
| `host` / `-H` | 远端 IP 或域名（必填） |
| `-u, --user` | 登录用户名（必填） |
| `-p, --port` | SSH 端口，默认 22 |
| `--password` | 密码；不推荐，会留在 shell 历史里 |
| `--password-stdin` | 从标准输入读第一行作为密码 |
| `-i, --key` | 指定要安装的公钥文件（`.pub`；也接受私钥路径并自动找同名 `.pub`） |
| `--alias` | 额外写入 `~/.ssh/config` 的 `Host` 别名 |
| `--timeout` | 连接超时秒数，默认 10 |
| `--generate-key` | 本机没有公钥时自动生成 ed25519 |
| `-y, --yes` | 自动确认（没有公钥时也自动生成） |
| `--no-verify` | 安装后不做 BatchMode 复验 |
| `--dry-run` | 只打印计划，不连接远端 |
| `-v, --verbose` | 打印远端失败命令的 stderr |
| `--version` | 版本号 |

### 工作流程

1. **选公钥**：`~/.ssh/id_ed25519.pub` 优先，其次 `id_rsa.pub`；没有就询问是否生成。
2. **密码登录**：paramiko 用密码登录一次，并显示远端主机公钥的 SHA256 指纹。
   若本机 `~/.ssh/known_hosts` 里已有该主机的记录，会先校验，不一致直接报错退出。
3. **安装公钥**：远端是 Linux/macOS 时用 `sh -s` 喂脚本；是 Windows 时用 PowerShell
   `-EncodedCommand`。两者都只做「去重后追加」，并修正权限 / ACL。
4. **复验**：调用本机 `ssh`，`BatchMode=yes`、`PreferredAuthentications=publickey`、
   `IdentitiesOnly=yes`，远端执行 `echo AUTO_SSH_OK`。这条命令不弹任何提示，
   能过就说明没有用到密码。
5. **可选别名**：`--alias` 时写 `~/.ssh/config`，已存在同名 `Host` 则跳过不覆盖。

### 远端支持

| 远端 | 公钥写入位置 | 额外处理 |
| --- | --- | --- |
| Linux / macOS | `~/.ssh/authorized_keys` | `~/.ssh` 700、文件 600；有 SELinux 则 `restorecon` |
| Windows 普通账号 | `%USERPROFILE%\.ssh\authorized_keys` | `icacls` 去继承，只留本人 / SYSTEM / Administrators |
| Windows 管理员账号 | `C:\ProgramData\ssh\administrators_authorized_keys` | 同上；写该文件需要管理员权限，详见常见问题 |
| Windows + Git Bash 默认 shell | 同上（仍走 PowerShell 路径） | `uname` 返回 `MINGW*` 时也会识别为 Windows |

> Windows 远端需要目标机安装 **OpenSSH Server**（设置 → 系统 → 可选功能），并且
> `sshd` 服务正在运行。

### 退出码

| 码 | 含义 |
| --- | --- |
| 0 | 成功，免密登录已生效 |
| 2 | 用户名或密码被拒（不会反复重试，避免触发 fail2ban） |
| 3 | 公钥已安装，但复验仍要密码 |
| 4 | 本机没有可用的公钥 |
| 5 | 连不上远端（网络 / 端口 / 防火墙） |
| 6 | 主机密钥冲突（`known_hosts` 旧记录对不上） |
| 7 | 参数缺失或不合法 |
| 8 | 远端写入 `authorized_keys` 失败 |

### 安全说明

- 密码只存在于进程内存和一次 SSH 握手；不写文件、不进命令行参数、不进日志。
- 远端主机密钥首次连接会被接受并显示 SHA256 指纹；已有记录时会校验。
- 不改 `sshd` 配置、不碰 sudo、不删除用户已有的公钥。
- 只追加公钥；重复执行不会产生重复行，也不会动其它行。
- exe 没有代码签名，Windows 可能提示「未知发布者」，这是正常现象（见常见问题）。
- **如果密码曾经出现在对话、聊天记录或终端回显里，请事后轮换一次。**

### 常见问题

**公钥装上了，登录仍要密码（退出码 3）**

脚本会打印远端 `~`、`~/.ssh`、`authorized_keys` 的权限。sshd 要求：
`~` 不能对组或其他用户可写，`~/.ssh` 700，`authorized_keys` 600。
SELinux 机器（麒麟 / CentOS 等）再执行一次 `restorecon -R ~/.ssh`。
另外确认 `/etc/ssh/sshd_config`（含 `sshd_config.d/*.conf`）没有 `PubkeyAuthentication no`。

**提示 `REMOTE HOST IDENTIFICATION HAS CHANGED`**

远端重装过系统或换了主机密钥。确认无误后删掉旧记录：

```powershell
ssh-keygen -R 192.168.1.100
```

**远端是 Windows，公钥写不进去**

- 先确认装了 OpenSSH Server 且 `sshd` 服务在运行；
- 普通账号：工具会写 `%USERPROFILE%\.ssh\authorized_keys` 并用 `icacls` 修 ACL；
- 管理员账号：Windows 默认 `sshd_config` 有 `Match Group administrators`，sshd 只认
  `C:\ProgramData\ssh\administrators_authorized_keys`。SSH 会话通常没有权限写它，
  工具检测到会打印提示。到那台机器上用**管理员 PowerShell** 追加公钥：

  ```powershell
  Add-Content -LiteralPath "C:\ProgramData\ssh\administrators_authorized_keys" `
              -Value (Get-Content "$env:USERPROFILE\.ssh\id_ed25519.pub")
  ```

  或者把那段 `Match Group administrators` 从 `sshd_config` 里去掉并重启 sshd。

**远端需要 OTP / 动态码**

密码代替不了 OTP，本工具会停在「密码登录被拒」。请改用可见终端手动
`ssh-copy-id`，或换用其它认证方式。

**私钥带口令**

`BatchMode` 下无法输入口令，复验会失败（但公钥其实已经装好）。先 `ssh-add 私钥`，
或 `ssh-keygen -p -f 私钥` 去掉口令。

**本机 `ssh` 没自动用上这把钥匙**

用 `-i` 指定了非默认私钥时，日常 `ssh` 不会主动加载它。用 `--alias` 写一条
`IdentityFile`，或在 `~/.ssh/config` 里手工加。

**Windows 提示「未知发布者 / SmartScreen 已阻止」**

exe 没有代码签名，点「更多信息 → 仍要运行」。企业环境可以自行签名后再分发。

### 从源码构建

需要 Python 3.9+、PyInstaller，以及 NSIS（`makensis`，默认安装位置或 PATH 中）：

```powershell
python -m pip install -r requirements.txt -r requirements-build.txt
.\build.ps1                  # 生成 dist\auto-ssh.exe 和 dist\auto-ssh-<版本>-setup.exe
.\build.ps1 -SkipInstaller   # 只生成单文件 exe
.\build.ps1 -SkipExe         # 只重新打安装包
```

构建流程（`build/build.py`）：

1. `build/make_icon.py` 生成图标；
2. 生成 Windows 版本资源；
3. PyInstaller `--onefile --console` 打包 `entry.py`；
4. 冒烟测试：`--version`、`--selftest`（tkinter / paramiko / 模块导入）、`--dry-run`；
5. `build/make_nsis.py` 渲染 NSIS 脚本（UTF-8 BOM，中文界面）；
6. `makensis` 编译安装包，产物在 `dist/`。

### 测试

```powershell
python -m unittest discover -s tests -v
```

共 44 个测试，全部离线，不访问网络、不碰真实 `~/.ssh`：

- `tests/test_auto_ssh.py`：公钥校验、脚本生成、`~/.ssh/config` 写入、退出码分类、
  PowerShell 安装脚本的真实执行（BOM / 幂等 / 管理员分支）、CLI 参数解析；
- `tests/test_e2e_fake_sshd.py`：内置一个 paramiko 假 sshd（`tests/fake_sshd.py`），
  真实走完「密码登录 → 装公钥 → 只用公钥复验」，覆盖 Linux 与 Windows 两种远端、
  错密码（退出码 2）、端口不通（退出码 5）、`authorized_keys` 末尾没有换行等场景。

### 项目结构

| 路径 | 说明 |
| --- | --- |
| `auto_ssh.py` | 核心逻辑与命令行入口 |
| `auto_ssh_gui.py` | tkinter 图形界面 |
| `auto_ssh_gui.pyw` | 无控制台启动器（源码双击用） |
| `entry.py` | 打包入口，按参数分派窗口 / 命令行 |
| `auto-ssh.cmd` | 源码版 Windows 命令行入口 |
| `build/` | 图标、版本资源、NSIS 安装脚本、构建编排 |
| `build.ps1` | 一键构建 |
| `tests/` | 单元测试 + 假 sshd 端到端测试 |
| `requirements.txt` | 运行依赖（paramiko） |
| `requirements-build.txt` | 构建依赖（PyInstaller） |

### 许可证

本仓库未声明开源许可证，默认保留所有权利。如需在其它项目中使用，请先联系作者。

---

## English

### What it does

Give it a remote IP, a username and a password. auto-ssh logs in once with the password,
appends your local public key to the remote `authorized_keys`, then verifies with the local
`ssh -o BatchMode=yes -o PreferredAuthentications=publickey`. If that succeeds, password
login is no longer needed.

The password is used exactly once: it is never written to disk, never passed on a command
line and never logged. After setup, DSH / your terminal / any other tool no longer needs to
store it.

The client runs on Windows 10/11 x64 (single-file executable) or anywhere with Python 3.9+.
Remotes can be **Linux, macOS, or Windows (OpenSSH Server)**.

### Features

- **One command / one window**: IP, username, password — everything else is automatic.
- **Idempotent**: reruns never duplicate the key and never rewrite or delete existing lines.
- **Automatic key choice**: `id_ed25519.pub` first, then `id_rsa.pub`; offers to generate a key
  when none exists. If `ssh-keygen` is missing, paramiko generates a 3072-bit RSA key instead.
- **Linux / macOS**: `umask 077`, `~/.ssh` 700, `authorized_keys` 600, plus
  `restorecon -R ~/.ssh` when SELinux is present.
- **Windows**: regular accounts get `%USERPROFILE%\.ssh\authorized_keys`; members of
  Administrators are handled through the stock `Match Group administrators` rule and
  `C:\ProgramData\ssh\administrators_authorized_keys`. Both get an `icacls` lock-down
  (owner / SYSTEM / Administrators only).
- **Publickey-only verification**: `BatchMode=yes` + `PreferredAuthentications=publickey`.
  If it passes, no password was used. Failures print remote permission, sshd service and
  `PubkeyAuthentication` diagnostics.
- **Two front ends**: GUI and CLI in the same binary — no arguments opens the window,
  arguments run the CLI.
- **Optional alias**: `--alias web` writes a `~/.ssh/config` entry so `ssh web` just works.
- **Security**: the password lives in memory and one SSH handshake; host fingerprints are
  shown, known hosts are verified.
- **Exit codes**: 0/2/3/4/5/6/7/8 for scripting and automation.

### Download

The [**Releases**](https://github.com/xbbkok/auto-ssh/releases/latest) page has two files
(binaries are not committed to the repository):

| File | Description |
| --- | --- |
| `auto-ssh-1.0.0-setup.exe` | Installer (recommended): per-user install, Start Menu, optional desktop shortcut and PATH |
| `auto-ssh.exe` | Portable single file: copy anywhere and run; no registry, no service |

Requires **Windows 10 / 11 x64**. Python and paramiko are bundled — the target machine needs
no runtime.

### Quick start

#### Installer (recommended)

1. Download and run `auto-ssh-1.0.0-setup.exe`;
2. Pick a folder (default `%LOCALAPPDATA%\Programs\auto-ssh`, no admin rights needed);
3. Optionally keep "desktop shortcut" and "add to PATH" (PATH is on by default, so `auto-ssh`
   works in any terminal afterwards);
4. Start Menu gets "SSH 免密配置工具" and a command-line entry;
5. Uninstall from Settings → Apps, or the Start Menu shortcut. Uninstalling removes the
   program only — **your `~/.ssh` is untouched**.

#### Portable

Copy `auto-ssh.exe` anywhere and double-click for the GUI, or call it from a terminal.

#### From source

```powershell
python -m pip install -r requirements.txt
python auto_ssh.py 192.168.1.100 -u root
```

For the GUI double-click `auto_ssh_gui.pyw`, or run `auto-ssh.cmd`.

### Usage

GUI: fill in remote host, username, port (22 by default), password and an optional alias,
then press "开始配置". The log shows every step and the password field is cleared on success.

CLI:

```powershell
# Interactive password prompt (no echo)
auto-ssh 192.168.1.100 -u root

# Custom port + ssh alias
auto-ssh 192.168.1.100 -u user -p 2222 --alias web

# Scripted: read the password from stdin, never from argv
"your-password" | auto-ssh -H 192.168.1.100 -u user --password-stdin

# Show the plan without connecting
auto-ssh 192.168.1.100 -u user --dry-run
```

Afterwards:

```powershell
ssh user@192.168.1.100    # no password
ssh web                   # when --alias was used
```

How the executable dispatches:

| Invocation | Behaviour |
| --- | --- |
| Double-click / no arguments | Opens the GUI |
| With arguments | CLI, identical to `auto_ssh.py` |
| `auto-ssh.exe --gui` | Force the GUI |
| `auto-ssh.exe --cli` | Force the CLI |

### Options

| Option | Description |
| --- | --- |
| `host` / `-H` | Remote IP or hostname (required) |
| `-u, --user` | Login username (required) |
| `-p, --port` | SSH port, default 22 |
| `--password` | Password; discouraged, it stays in shell history |
| `--password-stdin` | Read the first stdin line as the password |
| `-i, --key` | Public key to install (`.pub`; a private key path also resolves its `.pub`) |
| `--alias` | Also write a `Host` alias into `~/.ssh/config` |
| `--timeout` | Connect timeout in seconds, default 10 |
| `--generate-key` | Generate an ed25519 key when none exists |
| `-y, --yes` | Assume yes (also generates a key when missing) |
| `--no-verify` | Skip the BatchMode verification |
| `--dry-run` | Print the plan without connecting |
| `-v, --verbose` | Print stderr of failed remote commands |
| `--version` | Print the version |

### How it works

1. **Pick a key**: `~/.ssh/id_ed25519.pub` first, then `id_rsa.pub`; ask before generating.
2. **Password login**: one paramiko session, printing the remote host key SHA256 fingerprint.
   When `~/.ssh/known_hosts` already has an entry, it is enforced.
3. **Install**: a `sh -s` script on Linux/macOS, a PowerShell `-EncodedCommand` script on
   Windows. Both only append after a dedupe check and fix permissions / ACLs.
4. **Verify**: the local `ssh` runs `echo AUTO_SSH_OK` with `BatchMode=yes`,
   `PreferredAuthentications=publickey` and `IdentitiesOnly=yes`. Any password use would fail
   under these options, so success proves publickey-only login.
5. **Alias**: with `--alias`, write `~/.ssh/config` unless a `Host` block already exists.

### Remote support

| Remote | Key location | Extra work |
| --- | --- | --- |
| Linux / macOS | `~/.ssh/authorized_keys` | `~/.ssh` 700, file 600, `restorecon` on SELinux |
| Windows, regular user | `%USERPROFILE%\.ssh\authorized_keys` | `icacls` lock-down (user / SYSTEM / Administrators) |
| Windows, administrator | `C:\ProgramData\ssh\administrators_authorized_keys` | Same ACL work; needs admin rights (see FAQ) |
| Windows with Git Bash as default shell | Same as above (PowerShell path) | `uname` returning `MINGW*` is detected as Windows |

> A Windows remote needs the **OpenSSH Server** optional feature installed and the `sshd`
> service running.

### Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Success, passwordless login works |
| 2 | Username/password rejected (no retries, to avoid fail2ban) |
| 3 | Key installed but verification still asks for a password |
| 4 | No usable local public key |
| 5 | Cannot reach the host (network / port / firewall) |
| 6 | Host key conflict (`known_hosts` mismatch) |
| 7 | Missing or invalid arguments |
| 8 | Remote could not write `authorized_keys` |

### Security

- The password only lives in process memory and one SSH handshake — no file, no argv, no log.
- Host keys are accepted on first use with a printed SHA256 fingerprint, and enforced when a
  `known_hosts` entry exists.
- `sshd` configuration is never touched, sudo is never used, existing keys are never deleted.
- Keys are only appended; reruns neither duplicate nor modify other lines.
- The executable is unsigned, so Windows may show "unknown publisher" — see the FAQ.
- **If the password ever appeared in a chat, log or terminal echo, rotate it afterwards.**

### FAQ

**Key installed but ssh still asks for a password (exit code 3)**

The tool prints the remote `~`, `~/.ssh` and `authorized_keys` permissions. sshd requires the
home directory to be non-group/world-writable, `~/.ssh` 700 and `authorized_keys` 600. On
SELinux systems run `restorecon -R ~/.ssh`. Also make sure `PubkeyAuthentication no` does not
appear in `/etc/ssh/sshd_config` (or `sshd_config.d/*.conf`).

**`REMOTE HOST IDENTIFICATION HAS CHANGED`**

The remote was rebuilt or its host key changed. After confirming it is expected:

```powershell
ssh-keygen -R 192.168.1.100
```

**Windows remote rejects the key**

- Make sure OpenSSH Server is installed and `sshd` is running;
- Regular users: the tool writes `%USERPROFILE%\.ssh\authorized_keys` and fixes its ACL;
- Administrators: the stock `sshd_config` contains `Match Group administrators`, so sshd only
  reads `C:\ProgramData\ssh\administrators_authorized_keys`. An SSH session usually cannot
  write that file; the tool detects this and tells you. On the Windows machine, in an
  **administrator PowerShell**:

  ```powershell
  Add-Content -LiteralPath "C:\ProgramData\ssh\administrators_authorized_keys" `
              -Value (Get-Content "$env:USERPROFILE\.ssh\id_ed25519.pub")
  ```

  Alternatively remove the `Match Group administrators` block and restart sshd.

**The remote requires OTP / 2FA**

A password cannot replace OTP; the tool will stop at "password login rejected". Use an
interactive `ssh-copy-id`, or a different authentication method.

**Private key has a passphrase**

`BatchMode` cannot prompt for it, so verification fails (the key is already installed). Run
`ssh-add <key>` or remove the passphrase with `ssh-keygen -p -f <key>`.

**Plain `ssh` does not use the key**

If you passed a non-default key with `-i`, plain `ssh` will not offer it. Use `--alias`
(which writes `IdentityFile`) or add an entry to `~/.ssh/config`.

**Windows SmartScreen blocks the exe**

The binaries are unsigned. Click "More info → Run anyway". Enterprises can sign them
themselves before distributing.

### Build from source

Requires Python 3.9+, PyInstaller and NSIS (`makensis` in PATH or its default location):

```powershell
python -m pip install -r requirements.txt -r requirements-build.txt
.\build.ps1                  # dist\auto-ssh.exe + dist\auto-ssh-<version>-setup.exe
.\build.ps1 -SkipInstaller   # portable exe only
.\build.ps1 -SkipExe         # installer only
```

Pipeline (`build/build.py`): icon → Windows version resource → PyInstaller onefile →
smoke tests (`--version`, `--selftest`, `--dry-run`) → `build/make_nsis.py` renders the NSIS
script (UTF-8 BOM, Chinese UI) → `makensis` builds the installer.

### Tests

```powershell
python -m unittest discover -s tests -v
```

44 offline tests; no network and no real `~/.ssh`:

- `tests/test_auto_ssh.py`: key validation, script generation, `~/.ssh/config` handling,
  exit-code classification, real PowerShell installer execution (BOM / idempotency / admin
  branch), CLI parsing;
- `tests/test_e2e_fake_sshd.py`: an in-process paramiko fake sshd (`tests/fake_sshd.py`) that
  runs the whole password-login → install → publickey-verify flow for both Linux and Windows
  remotes, plus wrong password (exit 2), closed port (exit 5) and a key file without a
  trailing newline.

### Project layout

| Path | Purpose |
| --- | --- |
| `auto_ssh.py` | Core logic and CLI |
| `auto_ssh_gui.py` | tkinter GUI |
| `auto_ssh_gui.pyw` | Console-less launcher for source use |
| `entry.py` | Frozen-app entry point (GUI vs CLI dispatch) |
| `auto-ssh.cmd` | Source-mode Windows launcher |
| `build/` | Icon, version resource, NSIS script, build orchestration |
| `build.ps1` | One-command build |
| `tests/` | Unit tests and the fake-sshd end-to-end suite |
| `requirements.txt` | Runtime dependency (paramiko) |
| `requirements-build.txt` | Build dependency (PyInstaller) |

### License

No license is declared; all rights are reserved by default. Contact the author before reusing
the code in another project.
