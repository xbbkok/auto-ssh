# -*- coding: utf-8 -*-
"""Tiny desktop front-end for auto_ssh.py.

Double-click this file (pythonw opens it without a console), fill in the
remote IP, username and password, press the button. All the work is done by
auto_ssh.configure() on a background thread so the window stays responsive.
"""

from __future__ import annotations

import getpass
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import auto_ssh


class App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.queue: "queue.Queue[str]" = queue.Queue()
        self.worker: "threading.Thread | None" = None

        root.title("SSH 免密配置工具 - auto-ssh")
        root.geometry("680x520")
        root.minsize(600, 460)
        try:
            root.iconname("auto-ssh")
        except Exception:
            pass

        outer = ttk.Frame(root, padding=14)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)

        title = ttk.Label(outer, text="把本机公钥装到远端，实现 SSH 免密登录",
                          font=("Segoe UI", 11, "bold"))
        title.grid(row=0, column=0, sticky="w", pady=(0, 10))

        form = ttk.LabelFrame(outer, text=" 连接信息 ", padding=10)
        form.grid(row=1, column=0, sticky="ew")
        form.columnconfigure(1, weight=1)

        self.host_var = tk.StringVar()
        self.user_var = tk.StringVar(value=getpass.getuser())
        self.port_var = tk.StringVar(value="22")
        self.pass_var = tk.StringVar()
        self.alias_var = tk.StringVar()
        self.verify_var = tk.BooleanVar(value=True)

        self._row(form, 0, "远端 IP / 域名", ttk.Entry(form, textvariable=self.host_var))
        self._row(form, 1, "用户名", ttk.Entry(form, textvariable=self.user_var))
        self._row(form, 2, "端口", ttk.Entry(form, textvariable=self.port_var, width=8), sticky="w")
        self._row(form, 3, "密码", ttk.Entry(form, textvariable=self.pass_var, show="*"))
        self._row(form, 4, "SSH 别名（可选）",
                  ttk.Entry(form, textvariable=self.alias_var))

        options = ttk.Frame(form)
        options.grid(row=5, column=1, sticky="w", pady=(6, 0))
        ttk.Checkbutton(options, text="安装后用本机 ssh 复验", variable=self.verify_var).pack(side="left")

        actions = ttk.Frame(outer)
        actions.grid(row=2, column=0, sticky="ew", pady=10)
        self.button = ttk.Button(actions, text="开始配置", command=self.start)
        self.button.pack(side="left")
        ttk.Button(actions, text="清空日志", command=self.clear_log).pack(side="left", padx=8)
        self.status = ttk.Label(actions, text="就绪", foreground="#555")
        self.status.pack(side="right")

        log_frame = ttk.LabelFrame(outer, text=" 日志 ", padding=6)
        log_frame.grid(row=3, column=0, sticky="nsew")
        outer.rowconfigure(3, weight=1)
        self.log_text = tk.Text(log_frame, height=14, wrap="word", state="disabled",
                                background="#111", foreground="#d6d6d6",
                                insertbackground="#d6d6d6", relief="flat")
        scroll = ttk.Scrollbar(log_frame, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scroll.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        self.root.after(100, self._drain)
        self.root.bind("<Return>", lambda _event: self.start())

    @staticmethod
    def _row(parent: ttk.LabelFrame, row: int, label: str, widget: ttk.Widget,
             sticky: str = "ew") -> None:
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=3)
        widget.grid(row=row, column=1, sticky=sticky, pady=3)

    # -- logging ---------------------------------------------------------- #
    def log(self, message: str) -> None:
        self.queue.put(message)

    def _drain(self) -> None:
        try:
            while True:
                message = self.queue.get_nowait()
                self.log_text.configure(state="normal")
                self.log_text.insert("end", message + "\n")
                self.log_text.see("end")
                self.log_text.configure(state="disabled")
        except queue.Empty:
            pass
        self.root.after(100, self._drain)

    def clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _set_busy(self, busy: bool) -> None:
        self.button.configure(state="disabled" if busy else "normal")
        self.status.configure(text="处理中..." if busy else "就绪")

    # -- work ------------------------------------------------------------- #
    def start(self) -> None:
        if self.worker and self.worker.is_alive():
            return
        host = self.host_var.get().strip()
        user = self.user_var.get().strip()
        if not host or not user:
            messagebox.showwarning("缺少信息", "请填写远端 IP / 域名和用户名。")
            return
        try:
            port = int(self.port_var.get().strip() or "22")
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            messagebox.showwarning("端口不对", "端口必须是 1-65535 之间的整数。")
            return
        password = self.pass_var.get()
        if not password:
            messagebox.showwarning("缺少密码", "请填写登录密码。")
            return

        settings = auto_ssh.Settings(
            host=host,
            user=user,
            port=port,
            password=password,
            alias=self.alias_var.get().strip(),
            verify=self.verify_var.get(),
        )
        ctx = auto_ssh.Context.default()
        if auto_ssh.pick_public_key(ctx, None) is None:
            if not messagebox.askyesno(
                    "没有公钥",
                    "本机还没有 SSH 公钥，现在生成一把 ed25519 密钥吗？\n"
                    "（只会新建 ~/.ssh/id_ed25519，不会覆盖已有文件）"):
                return
        self._set_busy(True)
        self.log("")
        self.log(f"===== {user}@{host}:{port} =====")
        self.worker = threading.Thread(
            target=self._run, args=(settings,), daemon=True
        )
        self.worker.start()

    def _run(self, settings: auto_ssh.Settings) -> None:
        try:
            ctx = auto_ssh.Context.default()
            if auto_ssh.pick_public_key(ctx, None) is None:
                pub = auto_ssh.generate_keypair(ctx, self.log)
                settings.key_path = str(pub)
            result = auto_ssh.configure(settings, log=self.log)
        except auto_ssh.Failure as exc:
            self.log(f"[X] {exc.message}")
            if exc.detail:
                self.log(f"    {exc.detail}")
            self.root.after(0, lambda code=exc.code: self._finish(code, False))
            return
        except Exception as exc:  # unexpected: show it rather than die silently
            self.log(f"[X] 未预期的错误: {exc}")
            self.root.after(0, lambda: self._finish(1, False))
            return
        code = int(result.get("exit_code", 0))
        self.root.after(0, lambda: self._finish(code, True))

    def _finish(self, code: int, completed: bool) -> None:
        self._set_busy(False)
        if code == auto_ssh.EXIT_OK and completed:
            self.pass_var.set("")
            self.status.configure(text="配置成功", foreground="#1a7f37")
        elif code == auto_ssh.EXIT_STILL_PASSWORD:
            self.status.configure(text="公钥已装，验证未过", foreground="#b35900")
        else:
            self.status.configure(text=f"失败 (exit {code})", foreground="#b00020")


def main() -> None:
    root = tk.Tk()
    app = App(root)

    def on_close() -> None:
        if app.worker and app.worker.is_alive():
            if not messagebox.askyesno("仍在运行", "配置仍在进行，确定要退出吗？"):
                return
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.mainloop()


if __name__ == "__main__":
    main()
