# -*- coding: utf-8 -*-
"""Build orchestration for auto-ssh (portable exe + NSIS installer).

Called by build.ps1, but works on its own:

    python build/build.py
    python build/build.py --skip-installer
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
DIST = ROOT / "dist"
EXE = DIST / "auto-ssh.exe"


def read_version() -> str:
    out = subprocess.check_output(
        [sys.executable, "-c", "import auto_ssh; print(auto_ssh.VERSION)"],
        cwd=str(ROOT), text=True,
    )
    return out.strip()


def run(command: list[str], log_name: str) -> int:
    log_path = BUILD / log_name
    print("+ " + " ".join(str(part) for part in command))
    with open(log_path, "w", encoding="utf-8", errors="replace") as handle:
        proc = subprocess.run([str(part) for part in command], cwd=str(ROOT),
                              stdout=handle, stderr=subprocess.STDOUT)
    if proc.returncode != 0:
        print(f"---- {log_name} (tail) ----")
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in lines[-30:]:
            print(line)
        print(f"---- end {log_name} ----")
    return proc.returncode


def write_version_info(version: str) -> Path:
    parts = version.split(".")
    ver4 = f"({parts[0]}, {parts[1]}, {parts[2]}, 0)"
    text = f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={ver4}, prodvers={ver4},
    mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable('080404B0', [
        StringStruct('CompanyName', 'auto-ssh'),
        StringStruct('FileDescription', 'SSH passwordless login tool'),
        StringStruct('FileVersion', '{version}'),
        StringStruct('InternalName', 'auto-ssh'),
        StringStruct('OriginalFilename', 'auto-ssh.exe'),
        StringStruct('ProductName', 'auto-ssh'),
        StringStruct('ProductVersion', '{version}')
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)
"""
    path = BUILD / "version_info.txt"
    path.write_text(text, encoding="utf-8")
    return path


def find_makensis() -> str | None:
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", "")) / "NSIS" / "makensis.exe",
        Path(os.environ.get("ProgramFiles", "")) / "NSIS" / "makensis.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return shutil.which("makensis")


def build_exe(version: str) -> bool:
    print("\n-- [1/2] icon")
    code = run([sys.executable, BUILD / "make_icon.py"], "icon.log")
    if code != 0:
        return False

    print("\n-- [2/2] PyInstaller onefile")
    version_file = write_version_info(version)
    if EXE.exists():
        EXE.unlink()
    code = run([
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--console",
        "--name", "auto-ssh",
        "--icon", BUILD / "auto-ssh.ico",
        "--version-file", version_file,
        "--hidden-import", "auto_ssh",
        "--hidden-import", "auto_ssh_gui",
        "--distpath", DIST,
        "--workpath", BUILD / "pyinstaller",
        "--specpath", BUILD,
        ROOT / "entry.py",
    ], "pyinstaller.log")
    if code != 0 or not EXE.exists():
        return False

    print("\n-- smoke test")
    for args in (["--version"], ["--selftest"],
                 ["192.168.1.100", "-u", "tester", "--dry-run"]):
        proc = subprocess.run([str(EXE)] + args, capture_output=True,
                              text=True, encoding="utf-8", errors="replace",
                              timeout=120)
        print(f"auto-ssh.exe {' '.join(args)} -> exit {proc.returncode}")
        if proc.returncode != 0:
            print(proc.stdout)
            print(proc.stderr)
            return False
    return True


def build_installer(version: str) -> bool:
    print("\n-- NSIS installer")
    makensis = find_makensis()
    if not makensis:
        print("makensis.exe not found: install NSIS first")
        return False
    if run([sys.executable, BUILD / "make_nsis.py", version], "nsi.log") != 0:
        return False
    setup = DIST / f"auto-ssh-{version}-setup.exe"
    if setup.exists():
        setup.unlink()
    if run([makensis, BUILD / "installer.generated.nsi"], "makensis.log") != 0:
        return False
    return setup.exists()


def main() -> int:
    skip_exe = "--skip-exe" in sys.argv
    skip_installer = "--skip-installer" in sys.argv
    DIST.mkdir(exist_ok=True)
    (BUILD / "pyinstaller").mkdir(parents=True, exist_ok=True)

    version = read_version()
    print(f"== auto-ssh {version} ==")

    if not skip_exe and not build_exe(version):
        print("BUILD FAILED (exe)")
        return 1
    if not skip_installer and not build_installer(version):
        print("BUILD FAILED (installer)")
        return 1

    print("\n== artifacts ==")
    for path in sorted(DIST.glob("*.exe")):
        print(f"{path.name:<36} {path.stat().st_size / 1024 / 1024:6.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
