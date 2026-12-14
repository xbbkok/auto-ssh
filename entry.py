# -*- coding: utf-8 -*-
"""Entry point for the packaged executable.

One binary serves both audiences:

* double-click / no arguments  -> tkinter window (console hidden)
* any arguments                -> command line, exactly like auto_ssh.py
* `--gui` / `--cli`            -> force one of the two modes

When frozen with PyInstaller the process is a console app; the GUI mode hides
the console window right away so the user never sees a stray black box.
"""

from __future__ import annotations

import os
import sys


def _hide_console() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)
    except Exception:
        pass


def _error_box(message: str) -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "auto-ssh", 0x10)
    except Exception:
        pass


def _configure_streams() -> None:
    """Frozen builds ignore PYTHONIOENCODING, so piped output is UTF-8 by hand.

    A real console is left alone: Windows renders wide strings through the
    console API, which is already Unicode-safe.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            if not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def main() -> int:
    raw = sys.argv[1:]
    _configure_streams()

    if "--selftest" in raw:
        # Internal check used by the build: make sure the frozen bundle has
        # tkinter, paramiko and both app modules before shipping it.
        import tkinter

        root = tkinter.Tk()
        root.withdraw()
        root.update()
        root.destroy()

        import paramiko
        import auto_ssh
        import auto_ssh_gui  # noqa: F401

        print(f"selftest ok: auto-ssh {auto_ssh.VERSION}, "
              f"paramiko {paramiko.__version__}, tk {tkinter.TkVersion}")
        return 0

    force_gui = "--gui" in raw
    force_cli = "--cli" in raw
    args = [arg for arg in raw if arg not in ("--gui", "--cli")]
    gui_mode = force_gui or (not args and not force_cli)

    if gui_mode:
        _hide_console()
        try:
            import auto_ssh_gui

            auto_ssh_gui.main()
            return 0
        except Exception as exc:  # never fail silently in a windowed start
            _error_box(
                "无法启动图形界面:\n%s\n\n"
                "可以在命令行运行 auto-ssh.exe --help 使用命令行模式。" % exc
            )
            return 1

    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.kernel32.SetConsoleTitleW("auto-ssh")
        except Exception:
            pass
    import auto_ssh

    return auto_ssh.main(args)


if __name__ == "__main__":
    sys.exit(main())
