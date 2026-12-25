"""Окно управления ботом: токен, кнопка «Запустить/Остановить» и лог работы.

Запуск из исходников: .venv\\Scripts\\python.exe gui.py
Служебный режим для дочернего процесса из собранного exe: pinhelper.exe --run-bot
Служебный режим установщика: pinhelper.exe --place-shortcut (ставит ярлык на свободное место рабочего стола)
"""

from __future__ import annotations

import json
import math
import os
import queue
import random
import subprocess
import sys
import threading
from pathlib import Path


def _desktop_listview():
    """HWND списка значков рабочего стола (SysListView32) или None."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowExW.restype = wintypes.HWND
    user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]

    progman = user32.FindWindowW("Progman", None)
    defview = user32.FindWindowExW(progman, None, "SHELLDLL_DefView", None) if progman else None
    if not defview:
        found = []
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def callback(hwnd, _lparam):
            dv = user32.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None)
            if dv:
                found.append(dv)
            return True

        user32.EnumWindows(enum_proc(callback), 0)
        defview = found[0] if found else None
    if not defview:
        return None
    return user32.FindWindowExW(defview, None, "SysListView32", None) or None


def _pick_free_cell(others, step_x, step_y, origin_x, origin_y, right, bottom):
    """Свободная клетка под последним значком левой колонки, где ещё есть место."""
    if not others:
        return None
    occupied: dict[int, set[int]] = {}
    for x, y in others:
        c = max(round((x - origin_x) / step_x), 0)
        r = max(round((y - origin_y) / step_y), 0)
        occupied.setdefault(c, set()).add(r)
    max_col = (right - origin_x) // step_x - 1
    max_row = (bottom - origin_y) // step_y - 1
    if max_col < 0 or max_row < 0:
        return None
    for c in range(max_col + 1):
        rows = occupied.get(c, set())
        r = (max(rows) + 1) if rows else 0
        if r <= max_row:
            nx = origin_x + c * step_x
            ny = origin_y + r * step_y
            if any(abs(x - nx) < step_x and abs(y - ny) < step_y for x, y in others):
                continue
            return nx, ny
    return None


def place_desktop_shortcut(name: str = "pinhelper", timeout: float = 5.0) -> bool:
    """Ставит ярлык на свободное место рабочего стола (под последним значком колонки), не сдвигая остальные."""
    if sys.platform != "win32":
        return False
    import ctypes
    import time
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

    LVM_GETITEMCOUNT = 0x1004
    LVM_GETITEMPOSITION = 0x1010
    LVM_SETITEMPOSITION = 0x100F
    LVM_GETITEMTEXTW = 0x1073
    LVM_GETITEMSPACING = 0x1033

    class LVITEMW(ctypes.Structure):
        _fields_ = [
            ("mask", ctypes.c_uint),
            ("iItem", ctypes.c_int),
            ("iSubItem", ctypes.c_int),
            ("state", ctypes.c_uint),
            ("stateMask", ctypes.c_uint),
            ("pszText", ctypes.c_void_p),
            ("cchTextMax", ctypes.c_int),
            ("iImage", ctypes.c_int),
            ("lParam", ctypes.c_ssize_t),
            ("iIndent", ctypes.c_int),
            ("iGroupId", ctypes.c_int),
            ("cColumns", ctypes.c_uint),
            ("puColumns", ctypes.c_void_p),
            ("piColFmt", ctypes.c_void_p),
            ("iGroup", ctypes.c_int),
        ]

    class RECT(ctypes.Structure):
        _fields_ = [
            ("left", ctypes.c_long),
            ("top", ctypes.c_long),
            ("right", ctypes.c_long),
            ("bottom", ctypes.c_long),
        ]

    user32.SendMessageW.restype = ctypes.c_ssize_t
    user32.SendMessageW.argtypes = [wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM]
    user32.SystemParametersInfoW.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.VirtualAllocEx.restype = ctypes.c_void_p
    kernel32.VirtualAllocEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD, wintypes.DWORD]
    kernel32.VirtualFreeEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD]
    kernel32.WriteProcessMemory.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)
    ]
    kernel32.ReadProcessMemory.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)
    ]

    lv = _desktop_listview()
    if not lv:
        return False
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(lv, ctypes.byref(pid))
    hproc = kernel32.OpenProcess(0x0008 | 0x0010 | 0x0020 | 0x0400, False, pid.value)
    if not hproc:
        return False
    remote = kernel32.VirtualAllocEx(hproc, None, 4096, 0x1000 | 0x2000, 0x04)
    if not remote:
        kernel32.CloseHandle(hproc)
        return False

    pos_remote = remote + 2048

    def read_items():
        count = user32.SendMessageW(lv, LVM_GETITEMCOUNT, 0, 0)
        rows = []
        for i in range(count):
            item = LVITEMW()
            item.mask = 0x0001  # LVIF_TEXT
            item.iItem = i
            item.pszText = remote + 512
            item.cchTextMax = 260
            written = ctypes.c_size_t()
            kernel32.WriteProcessMemory(hproc, remote, ctypes.byref(item), ctypes.sizeof(item), ctypes.byref(written))
            user32.SendMessageW(lv, LVM_GETITEMTEXTW, i, remote)
            buf = ctypes.create_unicode_buffer(260)
            read = ctypes.c_size_t()
            kernel32.ReadProcessMemory(hproc, remote + 512, buf, 520, ctypes.byref(read))
            user32.SendMessageW(lv, LVM_GETITEMPOSITION, i, pos_remote)
            pt = wintypes.POINT()
            kernel32.ReadProcessMemory(hproc, pos_remote, ctypes.byref(pt), ctypes.sizeof(pt), ctypes.byref(read))
            rows.append((i, buf.value, pt.x, pt.y))
        return rows

    try:
        deadline = time.monotonic() + timeout
        items = []
        target = None
        while True:
            items = read_items()
            target = next((it for it in items if it[1].strip().lower() == name.lower()), None)
            if target is not None or time.monotonic() >= deadline:
                break
            time.sleep(0.1)
        if target is None:
            return False
        idx, _, cur_x, cur_y = target
        others = [(x, y) for (i, _n, x, y) in items if i != idx]
        if not others:
            return False

        spacing = user32.SendMessageW(lv, LVM_GETITEMSPACING, 0, 0) & 0xFFFFFFFF
        step_x, step_y = spacing & 0xFFFF, (spacing >> 16) & 0xFFFF
        if not (30 <= step_x <= 300 and 30 <= step_y <= 300):
            step_x, step_y = 76, 93
        origin_x = min(x for x, _y in others)
        origin_y = min(y for _x, y in others)

        work = RECT()
        user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(work), 0)
        if work.right <= 0 or work.bottom <= 0:
            return False
        cell = _pick_free_cell(others, step_x, step_y, origin_x, origin_y, work.right, work.bottom)
        if cell is None:
            return False
        new_x, new_y = cell

        if (cur_x, cur_y) != (new_x, new_y):
            lparam = ((new_y & 0xFFFF) << 16) | (new_x & 0xFFFF)
            user32.SendMessageW(lv, LVM_SETITEMPOSITION, idx, lparam)
        return True
    finally:
        kernel32.VirtualFreeEx(hproc, remote, 0, 0x8000)
        kernel32.CloseHandle(hproc)


if "--place-shortcut" in sys.argv:
    place_desktop_shortcut()
    sys.exit(0)

import main as bot_main  # noqa: E402

BASE_DIR = bot_main.BASE_DIR
LOG_PATH = BASE_DIR / "data" / "bot.log"

if "--run-bot" in sys.argv:
    bot_main.run()
    sys.exit()

import tkinter as tk  # noqa: E402
from tkinter import ttk  # noqa: E402

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# ------------------------------------------------------------------- темы
SNOW_KEY = "#010203"
THEMES = {
    "dark": {
        "label": "Тёмная",
        "bg": "#1e1f22",
        "panel": "#2b2d31",
        "border": "#3f4147",
        "fg": "#e8eaed",
        "muted": "#9aa0a6",
        "accent": "#5865f2",
        "accent_active": "#4752c4",
        "log_bg": "#141517",
        "log_fg": "#d6d9de",
        "select_bg": "#3a3d45",
        "green": "#57f287",
        "orange": "#faa61a",
        "red": "#f87171",
        "snow": False,
    },
    "light": {
        "label": "Светлая",
        "bg": "#ffffff",
        "panel": "#f3f4f6",
        "border": "#d1d5db",
        "fg": "#111827",
        "muted": "#6b7280",
        "accent": "#4f46e5",
        "accent_active": "#4338ca",
        "log_bg": "#f9fafb",
        "log_fg": "#111827",
        "select_bg": "#c7d2fe",
        "green": "#15803d",
        "orange": "#b45309",
        "red": "#b91c1c",
        "snow": False,
    },
    "newyear": {
        "label": "Новогодняя",
        "bg": "#0b1f33",
        "panel": "#12314d",
        "border": "#1f4d73",
        "fg": "#f1f7ff",
        "muted": "#a8c4dd",
        "accent": "#c0392b",
        "accent_active": "#962d22",
        "log_bg": "#071725",
        "log_fg": "#dcecff",
        "select_bg": "#234d6e",
        "green": "#6ee7a8",
        "orange": "#fbbf24",
        "red": "#f87171",
        "snow": True,
    },
}
DEFAULT_THEME = "dark"
THEME_PATH = BASE_DIR / "data" / "ui.json"


def read_theme() -> str:
    try:
        data = json.loads(THEME_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return DEFAULT_THEME
    key = data.get("theme") if isinstance(data, dict) else None
    return key if key in THEMES else DEFAULT_THEME


def save_theme(key: str) -> None:
    try:
        THEME_PATH.parent.mkdir(parents=True, exist_ok=True)
        THEME_PATH.write_text(json.dumps({"theme": key}), encoding="utf-8")
    except OSError:
        pass


class SnowOverlay:
    """Прозрачный слой поверх окна с падающим снегом; клики проходят сквозь него."""

    COUNT = 70

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.win: tk.Toplevel | None = None
        self.canvas: tk.Canvas | None = None
        self.flakes: list[dict] = []
        self.running = False
        self.after_id: str | None = None
        self._geometry: tuple[int, int, int, int] | None = None

    def start(self) -> None:
        if sys.platform != "win32":
            return
        if self.win is None:
            self._build()
        self.running = True
        self._sync()
        if self.after_id is None:
            self._tick()

    def stop(self) -> None:
        self.running = False
        if self.after_id is not None:
            try:
                self.root.after_cancel(self.after_id)
            except tk.TclError:
                pass
            self.after_id = None
        if self.win is not None:
            try:
                self.win.withdraw()
            except tk.TclError:
                pass

    def _build(self) -> None:
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.transient(self.root)
        win.configure(bg=SNOW_KEY)
        try:
            win.attributes("-transparentcolor", SNOW_KEY)
        except tk.TclError:
            pass
        canvas = tk.Canvas(win, bg=SNOW_KEY, highlightthickness=0, bd=0)
        canvas.pack(fill="both", expand=True)
        win.withdraw()
        self.win = win
        self.canvas = canvas
        # Во время перетаскивания окна таймеры after могут не срабатывать, а <Configure> приходит сразу.
        self.root.bind("<Configure>", self._on_root_configure, add="+")

    def _on_root_configure(self, event: tk.Event) -> None:
        if self.running and event.widget is self.root:
            self._sync()

    def _above_root(self) -> bool:
        """True, если слой со снегом сейчас выше окна (перетаскивание поднимает окно поверх него)."""
        if sys.platform != "win32" or self.win is None:
            return True
        try:
            import ctypes

            user32 = ctypes.windll.user32
            root_hwnd = user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            hwnd = user32.GetParent(self.win.winfo_id()) or self.win.winfo_id()
            h = user32.GetWindow(hwnd, 3)  # GW_HWNDPREV — следующее окно выше по z-порядку
            for _ in range(512):
                if not h:
                    return True
                if h == root_hwnd:
                    return False
                h = user32.GetWindow(h, 3)
            return False
        except Exception:
            return True

    def _click_through(self) -> None:
        if sys.platform != "win32" or self.win is None:
            return
        try:
            import ctypes

            hwnd = ctypes.windll.user32.GetParent(self.win.winfo_id()) or self.win.winfo_id()
            ex_style = ctypes.windll.user32.GetWindowLongW(hwnd, -20)
            ctypes.windll.user32.SetWindowLongW(hwnd, -20, ex_style | 0x00080000 | 0x00000020)
        except Exception:
            pass

    def _sync(self) -> None:
        if self.win is None:
            return
        if self.root.state() != "normal" or not self.root.winfo_viewable():
            if self.win.winfo_viewable():
                self.win.withdraw()
            return
        w, h = self.root.winfo_width(), self.root.winfo_height()
        if w <= 1 or h <= 1:
            return
        geometry = (w, h, self.root.winfo_rootx(), self.root.winfo_rooty())
        if geometry != self._geometry:
            resized = self._geometry is None or self._geometry[:2] != (w, h)
            self._geometry = geometry
            self.win.geometry(f"{w}x{h}+{geometry[2]}+{geometry[3]}")
            if resized and self.canvas is not None:
                self.canvas.config(width=w, height=h)
                self._make_flakes(w, h)
        if not self.win.winfo_viewable():
            self.win.deiconify()
            self.win.lift(self.root)
            # Стиль окна иногда сбрасывается при первом показе — ставим клики «сквозь» после него.
            self._click_through()
        elif not self._above_root():
            self.win.lift(self.root)

    def _make_flakes(self, w: int, h: int) -> None:
        if self.canvas is None:
            return
        if not self.flakes:
            self.flakes = [self._new_flake(w, h, initial=True) for _ in range(self.COUNT)]
            return
        for flake in self.flakes:
            flake["x"] = min(max(flake["x"], 0), w)
            flake["y"] = min(max(flake["y"], 0), h)
            r = flake["r"]
            self.canvas.coords(flake["item"], flake["x"] - r, flake["y"] - r, flake["x"] + r, flake["y"] + r)

    def _new_flake(self, w: int, h: int, *, initial: bool) -> dict:
        assert self.canvas is not None
        r = random.choice((1.5, 2.0, 2.5, 3.0, 3.5))
        x = random.uniform(0, w)
        y = random.uniform(0, h) if initial else random.uniform(-20, 0)
        item = self.canvas.create_oval(
            x - r,
            y - r,
            x + r,
            y + r,
            fill=random.choice(("#ffffff", "#ffffff", "#e0f2fe", "#bae6fd")),
            outline="",
        )
        return {
            "item": item,
            "x": x,
            "y": y,
            "r": r,
            "speed": random.uniform(0.8, 2.4) + r * 0.25,
            "drift": random.uniform(-0.35, 0.35),
            "phase": random.uniform(0, math.tau),
        }

    def _tick(self) -> None:
        if not self.running:
            self.after_id = None
            return
        self._sync()
        if self.canvas is not None and self.win is not None and self.win.winfo_viewable():
            w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
            if w > 1 and h > 1:
                for flake in self.flakes:
                    flake["y"] += flake["speed"]
                    flake["x"] += flake["drift"] + math.sin(flake["phase"] + flake["y"] * 0.025) * 0.35
                    if flake["y"] - flake["r"] > h:
                        flake["y"] = -flake["r"]
                        flake["x"] = random.uniform(0, w)
                    if flake["x"] < -flake["r"]:
                        flake["x"] = w + flake["r"]
                    elif flake["x"] > w + flake["r"]:
                        flake["x"] = -flake["r"]
                    r = flake["r"]
                    self.canvas.coords(
                        flake["item"], flake["x"] - r, flake["y"] - r, flake["x"] + r, flake["y"] + r
                    )
        self.after_id = self.root.after(40, self._tick)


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
        self.theme_key = read_theme()
        self.theme = THEMES[self.theme_key]
        self.status_key = "muted"

        root.title("pinhelper")
        root.geometry("580x500")
        root.minsize(520, 420)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.style = ttk.Style(root)
        self.style.theme_use("clam")

        self.frame = tk.Frame(root, padx=16, pady=14)
        self.frame.pack(fill="both", expand=True)

        self.header = tk.Frame(self.frame)
        self.header.pack(fill="x")
        self.title_label = tk.Label(
            self.header, text="pinhelper — закрепления под контролем", font=("Segoe UI", 13, "bold")
        )
        self.title_label.pack(side="left", anchor="w")
        self.theme_var = tk.StringVar(value=self.theme["label"])
        self.theme_menu = tk.OptionMenu(
            self.header,
            self.theme_var,
            *(theme["label"] for theme in THEMES.values()),
            command=self._on_theme_selected,
        )
        self.theme_menu.config(
            width=11,
            font=("Segoe UI", 9),
            relief="flat",
            bd=0,
            highlightthickness=0,
            cursor="hand2",
            padx=6,
            pady=2,
        )
        self.theme_menu.pack(side="right")

        self.subtitle_label = tk.Label(
            self.frame,
            text="Оставляю закреплёнными только нужные сообщения и посты, лишние закрепления снимаю.",
            wraplength=520,
            justify="left",
        )
        self.subtitle_label.pack(anchor="w", pady=(4, 10))

        self.token_row = tk.Frame(self.frame)
        self.token_row.pack(fill="x", pady=(0, 6))
        self.token_label = tk.Label(self.token_row, text="Токен бота:")
        self.token_label.pack(side="left")
        self.token_var = tk.StringVar(value=read_token())
        self.token_entry = tk.Entry(
            self.token_row,
            textvariable=self.token_var,
            show="*",
            relief="flat",
            highlightthickness=1,
        )
        self.token_entry.pack(side="left", fill="x", expand=True, padx=6, ipady=4)
        self.show_var = tk.BooleanVar(value=False)
        self.show_check = tk.Checkbutton(
            self.token_row,
            text="показать",
            variable=self.show_var,
            command=self._toggle_token,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self.show_check.pack(side="left")

        self.ctrl = tk.Frame(self.frame)
        self.ctrl.pack(fill="x", pady=(6, 10))
        self.button = tk.Button(
            self.ctrl,
            text="Запустить",
            width=16,
            command=self.toggle,
            fg="#ffffff",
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
        self.status_label = tk.Label(self.ctrl, textvariable=self.status_var, font=("Segoe UI", 10))
        self.status_label.pack(side="left", padx=12)

        self.log_frame = tk.Frame(self.frame)
        self.log_frame.pack(fill="both", expand=True)
        self.log = tk.Text(
            self.log_frame,
            height=12,
            state="disabled",
            wrap="word",
            font=("Consolas", 9),
            relief="flat",
            bd=0,
            padx=8,
            pady=6,
            highlightthickness=0,
        )
        self.scroll = ttk.Scrollbar(
            self.log_frame, orient="vertical", command=self.log.yview, style="Pin.Vertical.TScrollbar"
        )
        self.log.configure(yscrollcommand=self.scroll.set)
        self.scroll.pack(side="right", fill="y", padx=(1, 1), pady=1)
        self.log.pack(side="left", fill="both", expand=True, padx=(1, 0), pady=1)

        self.footer_label = tk.Label(
            self.frame,
            text="Закрытие окна сворачивает программу в трей. Полный выход — правый клик по иконке в трее → «Выход».",
            wraplength=540,
            justify="left",
            font=("Segoe UI", 8),
        )
        self.footer_label.pack(anchor="w", pady=(6, 0))

        self.snow = SnowOverlay(root)
        self._apply_theme(self.theme_key, save=False)
        self._append_log("Токен берётся из поля выше или из сохранённого файла .env.")

        self._start_tray()
        root.after(300, self._poll_log)
        root.after(400, self._autostart)

    # ------------------------------------------------------------------ UI
    def _apply_theme(self, key: str, *, save: bool = True) -> None:
        theme = THEMES[key]
        self.theme_key = key
        self.theme = theme
        self.theme_var.set(theme["label"])
        self.root.configure(bg=theme["bg"])
        for widget in (self.frame, self.header, self.token_row, self.ctrl):
            widget.configure(bg=theme["bg"])
        self.title_label.config(bg=theme["bg"], fg=theme["fg"])
        self.subtitle_label.config(bg=theme["bg"], fg=theme["muted"])
        self.token_label.config(bg=theme["bg"], fg=theme["fg"])
        self.token_entry.config(
            bg=theme["panel"],
            fg=theme["fg"],
            insertbackground=theme["fg"],
            highlightbackground=theme["border"],
            highlightcolor=theme["accent"],
        )
        self.show_check.config(
            bg=theme["bg"],
            fg=theme["fg"],
            activebackground=theme["bg"],
            activeforeground=theme["fg"],
            selectcolor=theme["panel"],
        )
        self.button.config(bg=theme["accent"], activebackground=theme["accent_active"])
        self.status_label.config(bg=theme["bg"], fg=theme[self.status_key])
        self.log_frame.config(bg=theme["border"])
        self.log.config(
            bg=theme["log_bg"],
            fg=theme["log_fg"],
            insertbackground=theme["log_fg"],
            selectbackground=theme["select_bg"],
        )
        self.footer_label.config(bg=theme["bg"], fg=theme["muted"])
        self.theme_menu.config(
            bg=theme["panel"],
            fg=theme["fg"],
            activebackground=theme["accent"],
            activeforeground="#ffffff",
            highlightbackground=theme["border"],
        )
        self.theme_menu["menu"].config(
            bg=theme["panel"],
            fg=theme["fg"],
            activebackground=theme["accent"],
            activeforeground="#ffffff",
        )
        self.style.configure(
            "Pin.Vertical.TScrollbar",
            background=theme["border"],
            troughcolor=theme["bg"],
            bordercolor=theme["bg"],
            darkcolor=theme["border"],
            lightcolor=theme["border"],
            arrowcolor=theme["fg"],
            gripcount=0,
        )
        self.style.map("Pin.Vertical.TScrollbar", background=[("active", theme["muted"])])
        if theme["snow"]:
            self.snow.start()
        else:
            self.snow.stop()
        if save:
            save_theme(key)

    def _on_theme_selected(self, label: str) -> None:
        for key, theme in THEMES.items():
            if theme["label"] == label:
                self._apply_theme(key)
                return

    def _toggle_token(self) -> None:
        self.token_entry.config(show="" if self.show_var.get() else "*")

    def _set_status(self, text: str, color_key: str) -> None:
        self.status_var.set(text)
        self.status_key = color_key
        self.status_label.config(fg=THEMES[self.theme_key][color_key])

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
        if self.theme["snow"]:
            self.snow.start()
        self.root.lift()
        self.root.focus_force()

    def hide_window(self) -> None:
        self.snow.stop()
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
            self._set_status("● Нужен токен", "orange")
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
            self._set_status("● Нужен токен", "orange")
            self._append_log("Токен не похож на настоящий. Вставьте токен от @BotFather в поле выше.")
            return
        try:
            bot_main._save_token(BASE_DIR / ".env", token)
        except OSError as exc:
            self._set_status("● Ошибка", "red")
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
            self._set_status("● Ошибка", "red")
            self._append_log(f"Не удалось запустить бота: {exc}")
            return

        self.button.config(text="Остановить")
        self._set_status("● Бот работает", "green")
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
            self._set_status("● Остановлен", "muted")
        else:
            self._set_status("● Бот не запустился — смотрите лог", "red")
        self._update_tray()

    def stop_bot(self) -> None:
        proc = self.proc
        if proc is None:
            return
        self.proc = None
        self._set_status("● Останавливаю…", "muted")
        kill_tree(proc)
        self.button.config(text="Запустить")
        self._set_status("● Остановлен", "muted")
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
        self.snow.stop()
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
