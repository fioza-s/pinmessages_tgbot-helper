"""Окно управления ботом: токен, кнопка «Запустить/Остановить» и лог работы.

Запуск из исходников: .venv\\Scripts\\python.exe gui.py
Служебный режим для дочернего процесса из собранного exe: pinhelper.exe --run-bot
"""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

import main as bot_main

BASE_DIR = bot_main.BASE_DIR
LOG_PATH = BASE_DIR / "data" / "bot.log"

if "--run-bot" in sys.argv:
    bot_main.run()
    sys.exit()

import tkinter as tk  # noqa: E402
from tkinter import ttk  # noqa: E402

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# тёмная тема
BG = "#1e1f22"
PANEL = "#2b2d31"
BORDER = "#3f4147"
FG = "#e8eaed"
MUTED = "#9aa0a6"
ACCENT = "#5865f2"
ACCENT_ACTIVE = "#4752c4"
LOG_BG = "#141517"
LOG_FG = "#d6d9de"
GREEN = "#57f287"
ORANGE = "#faa61a"
RED = "#f87171"


def read_token() -> str:
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return ""
    try:
        for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith("BOT_TOKEN="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


def kill_tree(proc: subprocess.Popen) -> None:
    """Останавливает дочерний процесс бота вместе с его дочерними процессами."""
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=NO_WINDOW,
        )
    else:
        proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


def make_tray_image():
    """Иконка в трее: синий значок с белой булавкой."""
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((2, 2, 62, 62), radius=14, fill=(88, 101, 242, 255))
    draw.ellipse((19, 11, 45, 37), fill=(255, 255, 255, 255))
    draw.polygon([(26, 33), (38, 33), (35, 50), (29, 50)], fill=(255, 255, 255, 255))
    draw.line((32, 47, 32, 57), fill=(255, 255, 255, 255), width=3)
    return img


class BotApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.proc: subprocess.Popen | None = None
        self.tray = None
        self.closing = False
        self.log_pos = 0
        self.events: queue.Queue[tuple[subprocess.Popen, int]] = queue.Queue()
        self.ui_queue: queue.Queue[str] = queue.Queue()

        root.title("pinhelper")
        root.geometry("580x500")
        root.minsize(500, 400)
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(
            "Dark.Vertical.TScrollbar",
            background=BORDER,
            troughcolor=BG,
            bordercolor=BG,
            darkcolor=BORDER,
            lightcolor=BORDER,
            arrowcolor=FG,
            gripcount=0,
        )
        style.map("Dark.Vertical.TScrollbar", background=[("active", "#52555c")])

        frame = tk.Frame(root, bg=BG, padx=16, pady=14)
        frame.pack(fill="both", expand=True)

        tk.Label(
            frame, text="pinhelper — закрепления под контролем", font=("Segoe UI", 13, "bold"), bg=BG, fg=FG
        ).pack(anchor="w")
        tk.Label(
            frame,
            text="Оставляю закреплёнными только нужные сообщения и посты, лишние закрепления снимаю.",
            wraplength=520,
            justify="left",
            bg=BG,
            fg=MUTED,
        ).pack(anchor="w", pady=(4, 10))

        token_row = tk.Frame(frame, bg=BG)
        token_row.pack(fill="x", pady=(0, 6))
        tk.Label(token_row, text="Токен бота:", bg=BG, fg=FG).pack(side="left")
        self.token_var = tk.StringVar(value=read_token())
        self.token_entry = tk.Entry(
            token_row,
            textvariable=self.token_var,
            show="*",
            bg=PANEL,
            fg=FG,
            insertbackground=FG,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
        )
        self.token_entry.pack(side="left", fill="x", expand=True, padx=6, ipady=4)
        self.show_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            token_row,
            text="показать",
            variable=self.show_var,
            command=self._toggle_token,
            bg=BG,
            fg=FG,
            activebackground=BG,
            activeforeground=FG,
            selectcolor=PANEL,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        ).pack(side="left")

        ctrl = tk.Frame(frame, bg=BG)
        ctrl.pack(fill="x", pady=(6, 10))
        self.button = tk.Button(
            ctrl,
            text="Запустить",
            width=16,
            command=self.toggle,
            bg=ACCENT,
            fg="#ffffff",
            activebackground=ACCENT_ACTIVE,
            activeforeground="#ffffff",
            relief="flat",
            bd=0,
            padx=10,
            pady=6,
            cursor="hand2",
            font=("Segoe UI", 10, "bold"),
        )
        self.button.pack(side="left")
        self.status_var = tk.StringVar(value="● Остановлен")
        self.status_label = tk.Label(ctrl, textvariable=self.status_var, bg=BG, fg=MUTED, font=("Segoe UI", 10))
        self.status_label.pack(side="left", padx=12)

        log_frame = tk.Frame(frame, bg=BORDER)
        log_frame.pack(fill="both", expand=True)
        self.log = tk.Text(
            log_frame,
            height=12,
            state="disabled",
            wrap="word",
            font=("Consolas", 9),
            bg=LOG_BG,
            fg=LOG_FG,
            insertbackground=LOG_FG,
            selectbackground="#3a3d45",
            relief="flat",
            bd=0,
            padx=8,
            pady=6,
            highlightthickness=0,
        )
        scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log.yview, style="Dark.Vertical.TScrollbar")
        self.log.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y", padx=(1, 1), pady=1)
        self.log.pack(side="left", fill="both", expand=True, padx=(1, 0), pady=1)

        tk.Label(
            frame,
            text="Закрытие окна сворачивает программу в трей. Полный выход — правый клик по иконке в трее → «Выход».",
            wraplength=540,
            justify="left",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=(6, 0))

        self._append_log("Токен берётся из поля выше или из файла .env рядом с программой.")

        self._start_tray()
        root.after(300, self._poll_log)
        root.after(400, self._autostart)

    # ------------------------------------------------------------------ UI
    def _toggle_token(self) -> None:
        self.token_entry.config(show="" if self.show_var.get() else "*")

    def _set_status(self, text: str, color: str) -> None:
        self.status_var.set(text)
        self.status_label.config(fg=color)

    def _append_log(self, text: str) -> None:
        self.log.config(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.config(state="disabled")

    def _drain_events(self) -> None:
        try:
            while True:
                proc, code = self.events.get_nowait()
                self._on_exit(code, proc)
        except queue.Empty:
            pass

    def _drain_ui(self) -> None:
        try:
            while True:
                cmd = self.ui_queue.get_nowait()
                if cmd == "show":
                    self.show_window()
                elif cmd == "toggle":
                    self.toggle()
                elif cmd == "quit":
                    self.quit_app()
                    return
                elif cmd.startswith("tray-error:"):
                    self.tray = None
                    self._append_log(f"Иконка в трее недоступна: {cmd.split(':', 1)[1]}")
        except queue.Empty:
            pass

    def _poll_log(self) -> None:
        if self.closing:
            return
        self._drain_events()
        self._drain_ui()
        if self.closing:
            return
        try:
            if LOG_PATH.exists():
                with open(LOG_PATH, "r", encoding="utf-8", errors="replace") as fh:
                    fh.seek(self.log_pos)
                    chunk = fh.read()
                    self.log_pos = fh.tell()
                if chunk:
                    self._append_log(chunk.rstrip("\n"))
        except OSError:
            pass
        self.root.after(300, self._poll_log)

    # -------------------------------------------------------------- трей
    def _start_tray(self) -> None:
        try:
            import pystray
        except Exception as exc:
            self._append_log(f"Иконка в трее недоступна: {exc}")
            return
        menu = pystray.Menu(
            pystray.MenuItem("Открыть окно", lambda icon, item: self.ui_queue.put("show"), default=True),
            pystray.MenuItem(
                lambda item: "Остановить бота" if self.is_running() else "Запустить бота",
                lambda icon, item: self.ui_queue.put("toggle"),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Выход", lambda icon, item: self.ui_queue.put("quit")),
        )
        try:
            self.tray = pystray.Icon("pinhelper", make_tray_image(), "pinhelper", menu)
        except Exception as exc:
            self.tray = None
            self._append_log(f"Иконка в трее недоступна: {exc}")
            return
        threading.Thread(target=self._run_tray, args=(self.tray,), daemon=True, name="tray").start()

    def _run_tray(self, tray) -> None:
        try:
            tray.run()
        except Exception as exc:
            self.ui_queue.put(f"tray-error:{exc}")

    def _update_tray(self) -> None:
        tray = self.tray
        if tray is None:
            return
        try:
            state = "бот работает" if self.is_running() else "бот остановлен"
            tray.title = f"pinhelper — {state}"
            tray.update_menu()
        except Exception:
            pass

    def show_window(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def hide_window(self) -> None:
        self.root.withdraw()
        if self.tray is not None:
            try:
                self.tray.notify("Бот продолжает работать в фоне", "pinhelper")
            except Exception:
                pass

    def _autostart(self) -> None:
        if ":" in self.token_var.get().strip():
            self.start_bot()
        else:
            self._set_status("● Нужен токен", ORANGE)
            self._append_log("Вставьте токен бота от @BotFather в поле выше и нажмите «Запустить».")

    # --------------------------------------------------------------- процесс
    def is_running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def toggle(self) -> None:
        if self.is_running():
            self.stop_bot()
        else:
            self.start_bot()

    def start_bot(self) -> None:
        if self.is_running():
            return
        token = self.token_var.get().strip()
        if ":" not in token:
            self._set_status("● Нужен токен", ORANGE)
            self._append_log("Токен не похож на настоящий. Вставьте токен от @BotFather в поле выше.")
            return
        try:
            bot_main._save_token(BASE_DIR / ".env", token)
        except OSError as exc:
            self._set_status("● Ошибка", RED)
            self._append_log(f"Не удалось сохранить токен в .env: {exc}")
            return

        try:
            LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            LOG_PATH.write_text("", encoding="utf-8")
        except OSError:
            pass
        self.log_pos = 0
        self._append_log(f"{'-' * 40}\nЗапускаю бота…")

        env = os.environ.copy()
        env["BOT_LOG_FILE"] = str(LOG_PATH)
        cmd = (
            [sys.executable, "--run-bot"]
            if getattr(sys, "frozen", False)
            else [sys.executable, str(BASE_DIR / "main.py")]
        )
        try:
            self.proc = subprocess.Popen(
                cmd,
                cwd=str(BASE_DIR),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=NO_WINDOW,
            )
        except OSError as exc:
            self.proc = None
            self._set_status("● Ошибка", RED)
            self._append_log(f"Не удалось запустить бота: {exc}")
            return

        self.button.config(text="Остановить")
        self._set_status("● Бот работает", GREEN)
        self._update_tray()
        threading.Thread(target=self._watch, args=(self.proc,), daemon=True).start()

    def _watch(self, proc: subprocess.Popen) -> None:
        self.events.put((proc, proc.wait()))

    def _on_exit(self, code: int, proc: subprocess.Popen) -> None:
        if self.proc is not proc:
            return
        self.proc = None
        self.button.config(text="Запустить")
        if code == 0:
            self._set_status("● Остановлен", MUTED)
        else:
            self._set_status("● Бот не запустился — смотрите лог", RED)
        self._update_tray()

    def stop_bot(self) -> None:
        proc = self.proc
        if proc is None:
            return
        self.proc = None
        self._set_status("● Останавливаю…", MUTED)
        kill_tree(proc)
        self.button.config(text="Запустить")
        self._set_status("● Остановлен", MUTED)
        self._append_log("Бот остановлен.")
        self._update_tray()

    def quit_app(self) -> None:
        if self.closing:
            return
        self.closing = True
        proc = self.proc
        self.proc = None
        if proc is not None:
            kill_tree(proc)
        tray = self.tray
        self.tray = None
        if tray is not None:
            try:
                tray.stop()
            except Exception:
                pass
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def on_close(self) -> None:
        if self.tray is not None:
            self.hide_window()
        else:
            self.quit_app()


def main_gui() -> None:
    root = tk.Tk()
    BotApp(root)
    root.mainloop()


if __name__ == "__main__":
    main_gui()
