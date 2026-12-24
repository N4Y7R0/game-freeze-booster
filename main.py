import os
import sys
import json
import time
import atexit
import ctypes
import threading
from tkinter import filedialog, messagebox
import psutil
import customtkinter as ctk
import pystray
from PIL import Image, ImageDraw

APP_DATA_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "GameFreezeBooster")
os.makedirs(APP_DATA_DIR, exist_ok=True)
CONFIG_FILE = os.path.join(APP_DATA_DIR, "config.json")

PROTECTED_PROCESSES = {
    "system", "registry", "smss.exe", "csrss.exe", "wininit.exe", "services.exe",
    "lsass.exe", "svchost.exe", "winlogon.exe", "explorer.exe", "dwm.exe",
    "taskmgr.exe", "audiodg.exe", "conhost.exe", "fontdrvhost.exe", "sihost.exe",
    "ctfmon.exe", "runtimebroker.exe", "searchhost.exe", "startmenuexperiencehost.exe",
    "python.exe", "py.exe", "gamefreezebooster.exe"
}

DEFAULT_GAMES = [
    "cs2.exe", "dota2.exe", "valorant-win64-shipping.exe", "gta5.exe",
    "cyberpunk2077.exe", "witcher3.exe", "rustclient.exe", "tarkov.exe",
    "escapefromtarkov.exe", "pubg-win64-shipping.exe", "fortniteclient-win64-shipping.exe",
    "minecraft.exe", "javaw.exe", "worldoftanks.exe", "stalcraft.exe"
]

DEFAULT_FREEZE_TARGETS = [
    "chrome.exe", "msedge.exe", "browser.exe", "opera.exe", "brave.exe", "firefox.exe",
    "qbittorrent.exe", "utorrent.exe", "bittorrent.exe", "mediaget.exe",
    "epicgameslauncher.exe", "steamwebhelper.exe", "battlenet.exe", "eadesktop.exe",
    "ubisoftconnect.exe", "wallpaper32.exe", "wallpaper64.exe", "onedrive.exe",
    "dropbox.exe", "yandexdisk2.exe", "telegram.exe"
]

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except Exception:
        return False

def create_tray_icon_image(active=False):
    """Рисует аккуратную иконку для системного трея без внешних файлов."""
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    bg_color = "#2ecc71" if active else "#1f6aa5"
    draw.ellipse((4, 4, size - 4, size - 4), fill=bg_color)
    # Рисуем крестовину снежинки внутри круга
    c = size // 2
    draw.line((c, 14, c, size - 14), fill="white", width=5)
    draw.line((14, c, size - 14, c), fill="white", width=5)
    draw.line((19, 19, size - 19, size - 19), fill="white", width=4)
    draw.line((19, size - 19, size - 19, 19), fill="white", width=4)
    return img

def resource_path(relative_path):
    base_path = getattr(sys, "_MEIPASS", os.path.abspath("."))
    return os.path.join(base_path, relative_path)

class GameFreezeBoosterApp(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("GameFreeze Booster v1.1 — Auto-Pause Optimizer")
        self.geometry("920x700")
        self.minsize(860, 650)
        icon_file = resource_path("booster_icon.ico")
        if os.path.exists(icon_file):
            self.after(200, lambda: self.iconbitmap(icon_file))


        self.config_data = self.load_config()
        self.games_list = list(self.config_data.get("games", DEFAULT_GAMES))
        self.targets_list = list(self.config_data.get("targets", DEFAULT_FREEZE_TARGETS))
        self.auto_mode = ctk.BooleanVar(value=self.config_data.get("auto_mode", True))
        self.high_priority = ctk.BooleanVar(value=self.config_data.get("high_priority", True))
        self.minimize_to_tray = ctk.BooleanVar(value=self.config_data.get("minimize_to_tray", True))

        self.is_boost_active = False
        self.active_game_name = None
        self.suspended_pids = set()
        self.monitor_running = True
        self.tray_icon = None

        atexit.register(self.emergency_resume_all)
        self.protocol("WM_DELETE_WINDOW", self.on_window_close)

        self.create_header()
        self.create_body()
        self.create_log_area()

        self.refresh_lists_ui()
        self.setup_tray()
        threading.Thread(target=self.monitor_loop, daemon=True).start()
        self.update_metrics_loop()

        if is_admin():
            self.log("✅ Права Администратора активны. Доступна заморозка любых фоновых служб и повышение приоритета игр.")
        else:
            self.log("⚠️ Запущено без прав Администратора. Некоторые защищённые процессы могут не замораживаться.")

    def load_config(self):
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def save_config(self):
        data = {
            "games": self.games_list,
            "targets": self.targets_list,
            "auto_mode": self.auto_mode.get(),
            "high_priority": self.high_priority.get(),
            "minimize_to_tray": self.minimize_to_tray.get(),
        }
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    # ================= СИСТЕМНЫЙ ТРЕЙ =================
    def setup_tray(self):
        menu = pystray.Menu(
            pystray.MenuItem("Открыть окно", self.restore_from_tray, default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("❄️ Заморозить сейчас", lambda: self.after(0, lambda: self.activate_boost("Ручной режим"))),
            pystray.MenuItem("🔥 Разморозить всё", lambda: self.after(0, self.deactivate_boost)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Выход (с разморозкой)", self.quit_app_completely)
        )
        self.tray_icon = pystray.Icon(
            "GameFreezeBooster",
            create_tray_icon_image(active=False),
            "GameFreeze Booster — Ожидание игры",
            menu
        )
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def update_tray_state(self, active, title_text):
        if self.tray_icon:
            try:
                self.tray_icon.icon = create_tray_icon_image(active=active)
                self.tray_icon.title = title_text
            except Exception:
                pass

    def hide_to_tray(self):
        self.withdraw()
        if self.tray_icon:
            try:
                self.tray_icon.notify("Утилита продолжает следить за запуском игр в фоне.", "GameFreeze Booster свёрнут в трей")
            except Exception:
                pass

    def restore_from_tray(self, icon=None, item=None):
        self.after(0, self._do_restore)

    def _do_restore(self):
        self.deiconify()
        self.lift()
        self.focus_force()

    def on_window_close(self):
        if self.minimize_to_tray.get():
            self.hide_to_tray()
        else:
            self.quit_app_completely()

    def quit_app_completely(self, icon=None, item=None):
        self.monitor_running = False
        self.emergency_resume_all()
        if self.tray_icon:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
        self.after(0, self.destroy)
    # ================= ШАПКА И СТАТУС БУСТА =================
    def create_header(self):
        header = ctk.CTkFrame(self)
        header.pack(fill="x", padx=15, pady=(12, 8))

        left = ctk.CTkFrame(header, fg_color="transparent")
        left.pack(side="left", padx=12, pady=10)

        ctk.CTkLabel(
            left,
            text="GameFreeze Booster",
            font=ctk.CTkFont(size=22, weight="bold")
        ).pack(anchor="w")

        self.status_badge = ctk.CTkLabel(
            left,
            text="⚪ Ожидание запуска игры...",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color="#4ea8de"
        )
        self.status_badge.pack(anchor="w", pady=(2, 0))

        self.metrics_label = ctk.CTkLabel(
            left,
            text="CPU: 0%  |  ОЗУ: 0%  |  Заморожено процессов: 0",
            font=ctk.CTkFont(size=12),
            text_color="gray"
        )
        self.metrics_label.pack(anchor="w")

        right = ctk.CTkFrame(header, fg_color="transparent")
        right.pack(side="right", padx=12, pady=10)

        ctk.CTkSwitch(
            right,
            text="Авто-режим слежения",
            variable=self.auto_mode,
            command=self.save_config
        ).pack(anchor="e", pady=2)

        ctk.CTkSwitch(
            right,
            text="Высокий приоритет CPU для игры",
            variable=self.high_priority,
            command=self.save_config
        ).pack(anchor="e", pady=2)

        ctk.CTkSwitch(
            right,
            text="Сворачивать в трей при закрытии",
            variable=self.minimize_to_tray,
            command=self.save_config
        ).pack(anchor="e", pady=2)

        btn_row = ctk.CTkFrame(right, fg_color="transparent")
        btn_row.pack(anchor="e", pady=(6, 0))

        ctk.CTkButton(
            btn_row,
            text="❄️ Заморозить",
            fg_color="#1f6aa5",
            width=120,
            command=lambda: self.activate_boost("Ручной режим")
        ).pack(side="left", padx=(0, 5))

        ctk.CTkButton(
            btn_row,
            text="🔥 Разморозить",
            fg_color="#2e8b57",
            width=120,
            command=self.deactivate_boost
        ).pack(side="left", padx=(0, 5))

        ctk.CTkButton(
            btn_row,
            text="🔽 В трей",
            fg_color="gray35",
            width=80,
            command=self.hide_to_tray
        ).pack(side="left")

    # ================= ОСНОВНАЯ ЧАСТЬ: ДВА СПИСКА =================
    def create_body(self):
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=15, pady=4)

        left_col = ctk.CTkFrame(body)
        left_col.pack(side="left", fill="both", expand=True, padx=(0, 7))

        ctk.CTkLabel(
            left_col,
            text="🎮 Игры (триггеры авто-буста)",
            font=ctk.CTkFont(size=15, weight="bold")
        ).pack(pady=(8, 4))

        add_game_bar = ctk.CTkFrame(left_col, fg_color="transparent")
        add_game_bar.pack(fill="x", padx=10, pady=4)

        self.entry_game = ctk.CTkEntry(add_game_bar, placeholder_text="Например: cs2.exe")
        self.entry_game.pack(side="left", fill="x", expand=True, padx=(0, 5))

        ctk.CTkButton(add_game_bar, text="+", width=36, command=self.add_game_from_entry).pack(side="left", padx=(0, 5))
        ctk.CTkButton(add_game_bar, text="Обзор .exe", width=85, fg_color="gray35", command=self.browse_game_exe).pack(side="left")

        self.games_scroll = ctk.CTkScrollableFrame(left_col, height=260)
        self.games_scroll.pack(fill="both", expand=True, padx=10, pady=(4, 10))

        right_col = ctk.CTkFrame(body)
        right_col.pack(side="right", fill="both", expand=True, padx=(7, 0))

        ctk.CTkLabel(
            right_col,
            text="❄️ Фоновые программы (на паузу)",
            font=ctk.CTkFont(size=15, weight="bold")
        ).pack(pady=(8, 4))

        add_target_bar = ctk.CTkFrame(right_col, fg_color="transparent")
        add_target_bar.pack(fill="x", padx=10, pady=4)

        self.entry_target = ctk.CTkEntry(add_target_bar, placeholder_text="Например: chrome.exe")
        self.entry_target.pack(side="left", fill="x", expand=True, padx=(0, 5))

        ctk.CTkButton(add_target_bar, text="+", width=36, command=self.add_target_from_entry).pack(side="left", padx=(0, 5))
        ctk.CTkButton(add_target_bar, text="Из активных", width=95, fg_color="gray35", command=self.open_process_picker).pack(side="left")

        self.targets_scroll = ctk.CTkScrollableFrame(right_col, height=260)
        self.targets_scroll.pack(fill="both", expand=True, padx=10, pady=(4, 10))
    def refresh_lists_ui(self):
        for w in self.games_scroll.winfo_children():
            w.destroy()
        for g in sorted(self.games_list):
            row = ctk.CTkFrame(self.games_scroll)
            row.pack(fill="x", pady=2)
            ctk.CTkLabel(row, text=g, anchor="w").pack(side="left", padx=8, pady=3)
            ctk.CTkButton(
                row, text="✕", width=28, height=24, fg_color="#a83232", hover_color="#822424",
                command=lambda name=g: self.remove_game(name)
            ).pack(side="right", padx=5, pady=3)

        for w in self.targets_scroll.winfo_children():
            w.destroy()
        for t in sorted(self.targets_list):
            row = ctk.CTkFrame(self.targets_scroll)
            row.pack(fill="x", pady=2)
            ctk.CTkLabel(row, text=t, anchor="w").pack(side="left", padx=8, pady=3)
            ctk.CTkButton(
                row, text="✕", width=28, height=24, fg_color="#a83232", hover_color="#822424",
                command=lambda name=t: self.remove_target(name)
            ).pack(side="right", padx=5, pady=3)

    def normalize_exe_name(self, raw):
        name = raw.strip().lower()
        if not name:
            return ""
        if not name.endswith(".exe"):
            name += ".exe"
        return name

    def add_game_from_entry(self):
        name = self.normalize_exe_name(self.entry_game.get())
        if name and name not in self.games_list:
            self.games_list.append(name)
            self.entry_game.delete(0, "end")
            self.save_config()
            self.refresh_lists_ui()
            self.log(f"🎮 Добавлена игра-триггер: {name}")

    def browse_game_exe(self):
        path = filedialog.askopenfilename(title="Выберите .exe файл игры", filetypes=[("Executable", "*.exe")])
        if path:
            name = os.path.basename(path).lower()
            if name not in self.games_list:
                self.games_list.append(name)
                self.save_config()
                self.refresh_lists_ui()
                self.log(f"🎮 Добавлена игра из файла: {name}")

    def remove_game(self, name):
        if name in self.games_list:
            self.games_list.remove(name)
            self.save_config()
            self.refresh_lists_ui()

    def add_target_from_entry(self):
        name = self.normalize_exe_name(self.entry_target.get())
        if not name:
            return
        if name in PROTECTED_PROCESSES:
            messagebox.showwarning("Защита системы", f"Процесс {name} является системным и не может быть заморожен.")
            return
        if name not in self.targets_list:
            self.targets_list.append(name)
            self.entry_target.delete(0, "end")
            self.save_config()
            self.refresh_lists_ui()
            self.log(f"❄️ Добавлен в список заморозки: {name}")

    def remove_target(self, name):
        if name in self.targets_list:
            self.targets_list.remove(name)
            self.save_config()
            self.refresh_lists_ui()

    def open_process_picker(self):
        picker = ctk.CTkToplevel(self)
        picker.title("Выбор запущенных процессов")
        picker.geometry("460x480")
        picker.grab_set()

        ctk.CTkLabel(picker, text="Нажмите «Добавить» напротив нужного процесса:", font=ctk.CTkFont(weight="bold")).pack(pady=8)
        scroll = ctk.CTkScrollableFrame(picker)
        scroll.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        proc_mem = {}
        for p in psutil.process_iter(["name", "memory_info"]):
            try:
                pname = (p.info["name"] or "").lower()
                if not pname or pname in PROTECTED_PROCESSES or pname in self.games_list:
                    continue
                mb = p.info["memory_info"].rss / (1024 * 1024)
                proc_mem[pname] = proc_mem.get(pname, 0.0) + mb
            except Exception:
                pass

        for pname, total_mb in sorted(proc_mem.items(), key=lambda x: x[1], reverse=True):
            row = ctk.CTkFrame(scroll)
            row.pack(fill="x", pady=2)
            ctk.CTkLabel(row, text=f"{pname}  ({total_mb:.0f} МБ)", anchor="w").pack(side="left", padx=8, pady=4)
            ctk.CTkButton(
                row, text="Добавить", width=80, height=24,
                command=lambda n=pname: self.add_picked_process(n)
            ).pack(side="right", padx=6, pady=4)

    def add_picked_process(self, name):
        if name not in self.targets_list and name not in PROTECTED_PROCESSES:
            self.targets_list.append(name)
            self.save_config()
            self.refresh_lists_ui()
            self.log(f"❄️ Добавлен из активных процессов: {name}")

    # ================= ЯДРО ЗАМОРОЗКИ / РАЗМОРОЗКИ =================
    def activate_boost(self, game_name):
        if self.is_boost_active:
            return
        self.is_boost_active = True
        self.active_game_name = game_name

        games_set = set(self.games_list)
        targets_set = set(self.targets_list) - games_set - PROTECTED_PROCESSES
        my_pid = os.getpid()

        frozen_names = set()
        for p in psutil.process_iter(["pid", "name"]):
            try:
                pid = p.info["pid"]
                pname = (p.info["name"] or "").lower()
                if pid == my_pid or not pname:
                    continue

                if pname in games_set and self.high_priority.get():
                    try:
                        p.nice(psutil.HIGH_PRIORITY_CLASS)
                    except Exception:
                        pass

                if pname in targets_set and pid not in self.suspended_pids:
                    p.suspend()
                    self.suspended_pids.add(pid)
                    frozen_names.add(pname)
            except Exception:
                pass

        self.after(0, lambda: self.status_badge.configure(
            text=f"🟢 БУСТ АКТИВЕН ({game_name}) — заморожено процессов: {len(self.suspended_pids)}",
            text_color="#2ecc71"
        ))
        self.update_tray_state(True, f"GameFreeze Booster — АКТИВЕН ({game_name})")

        if frozen_names:
            self.log(f"\n❄️ Игра [{game_name}] активна! Заморожены: {', '.join(sorted(frozen_names))} ({len(self.suspended_pids)} процессов).")
        else:
            self.log(f"\n🎮 Игра [{game_name}] активна. Фоновых целей для заморозки не найдено.")

    def deactivate_boost(self):
        if not self.is_boost_active and not self.suspended_pids:
            return

        resumed_count = 0
        for pid in list(self.suspended_pids):
            try:
                p = psutil.Process(pid)
                p.resume()
                resumed_count += 1
            except Exception:
                pass

        self.suspended_pids.clear()
        self.is_boost_active = False
        prev_game = self.active_game_name or "сессии"
        self.active_game_name = None

        self.after(0, lambda: self.status_badge.configure(
            text="⚪ Ожидание запуска игры...",
            text_color="#4ea8de"
        ))
        self.update_tray_state(False, "GameFreeze Booster — Ожидание игры")
        self.log(f"🔥 Завершение [{prev_game}]: разморожено процессов — {resumed_count}. Все программы работают в штатном режиме.")

    def emergency_resume_all(self):
        for pid in list(self.suspended_pids):
            try:
                psutil.Process(pid).resume()
            except Exception:
                pass
        self.suspended_pids.clear()

    def monitor_loop(self):
        while self.monitor_running:
            if self.auto_mode.get():
                games_set = set(self.games_list)
                detected_game = None
                for p in psutil.process_iter(["name"]):
                    try:
                        pname = (p.info["name"] or "").lower()
                        if pname in games_set:
                            detected_game = pname
                            break
                    except Exception:
                        pass

                if detected_game and not self.is_boost_active:
                    self.activate_boost(detected_game)
                elif not detected_game and self.is_boost_active and self.active_game_name != "Ручной режим":
                    self.deactivate_boost()

            time.sleep(2.5)

    def update_metrics_loop(self):
        try:
            cpu = psutil.cpu_percent(interval=None)
            ram = psutil.virtual_memory().percent
            self.metrics_label.configure(
                text=f"CPU: {cpu}%  |  ОЗУ: {ram}%  |  Заморожено процессов: {len(self.suspended_pids)}"
            )
        except Exception:
            pass
        self.after(2000, self.update_metrics_loop)

    def create_log_area(self):
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=15, pady=(4, 0))
        ctk.CTkLabel(header, text="Журнал событий:", font=ctk.CTkFont(size=13, weight="bold")).pack(side="left")
        ctk.CTkButton(header, text="Очистить", width=90, height=24, fg_color="gray30", command=lambda: self.log_box.delete("1.0", "end")).pack(side="right")

        self.log_box = ctk.CTkTextbox(self, height=130, font=ctk.CTkFont(family="Consolas", size=12))
        self.log_box.pack(fill="both", expand=False, padx=15, pady=(4, 12))

    def log(self, msg):
        self.after(0, lambda: (self.log_box.insert("end", msg + "\n"), self.log_box.see("end")))

if __name__ == "__main__":
    if not is_admin():
        ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, f'"{os.path.abspath(__file__)}"', None, 1
        )
        sys.exit(0)

    app = GameFreezeBoosterApp()
    app.mainloop()

