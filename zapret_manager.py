import os
import sys
import json
import socket
import ctypes
import threading
import subprocess
from datetime import datetime, timedelta

import customtkinter as ctk
from tkinter import filedialog
from PIL import Image, ImageDraw
import pystray

from zapret_core import ZapretController, NetworkTester, TrafficSniffer
from zapret_ui import build_main_interface, open_report_window

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

CONFIG_FILE = os.path.join(BASE_DIR, "zapret_manager_config.json")
PORT_FILE = os.path.join(BASE_DIR, ".instance_port")
MUTEX_NAME = "Global\\ZapretAutoManager_SingleInstance_Mutex"
TASK_NAME = "ZapretAutoManagerStartup"

_APP_MUTEX = None

DEFAULT_CONFIG = {
    "zapret_dir": "",
    "current_strategy": "",
    "last_full_check": "",
    "theme": "dark",
    "auto_apply": True,
    "test_urls": [
        {"name": "YouTube", "url": "https://youtube.com"},
        {"name": "Discord", "url": "https://discord.com"}
    ]
}

def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except Exception:
        return False

def check_already_running():
    global _APP_MUTEX
    kernel32 = ctypes.windll.kernel32
    _APP_MUTEX = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if kernel32.GetLastError() == 183:
        try:
            if os.path.exists(PORT_FILE):
                with open(PORT_FILE, "r") as f:
                    port = int(f.read().strip())
                with socket.create_connection(("127.0.0.1", port), timeout=0.5) as s:
                    s.sendall(b"ZAPRET_SHOW_WINDOW")
        except Exception:
            pass
        return True
    return False

def create_tray_icon():
    image = Image.new("RGB", (64, 64), color=(18, 18, 22))
    draw = ImageDraw.Draw(image)
    draw.ellipse((10, 10, 54, 54), fill=(59, 130, 246))
    draw.text((25, 20), "Z", fill=(255, 255, 255))
    return image

class ZapretManagerApp(ctk.CTk):
    def __init__(self, start_minimized=False):
        super().__init__()
        self.config = self.load_config()
        ctk.set_appearance_mode(self.config.get("theme", "dark"))
        ctk.set_default_color_theme("blue")

        self.controller = ZapretController(self.config)
        self.tester = NetworkTester()
        self.is_testing = False
        self.stop_requested = False

        self.title("Zapret Auto-Manager")
        self.geometry("700x580")
        self.minsize(640, 520)
        self.protocol("WM_DELETE_WINDOW", self.hide_to_tray)

        build_main_interface(self)
        self.setup_tray()
        self.start_instance_listener()
        self.update_status_loop()
        self.refresh_autostart_ui()

        self.sniffer = TrafficSniffer(
            controller=self.controller,
            get_current_strategy_cb=lambda: self.config.get("current_strategy"),
            log_cb=self.log,
            is_testing_cb=lambda: self.is_testing
        )


        if start_minimized:
            self.withdraw()

        if not self.config.get("zapret_dir") or not os.path.exists(self.config["zapret_dir"]):
            self.deiconify()
            self.after(500, self.select_zapret_folder)
        else:
            self.refresh_strategies_list()
            self.after(1500, lambda: self.start_background_check(force_full=False))
            self.after(6000, self.sniffer.start)

        self.after(60000, self.periodic_3day_check_loop)

    def load_config(self):
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for k, v in DEFAULT_CONFIG.items():
                        data.setdefault(k, v)
                    return data
            except Exception:
                pass
        return DEFAULT_CONFIG.copy()

    def save_config(self):
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(self.config, f, indent=4, ensure_ascii=False)

    def is_3_days_passed(self):
        last_str = self.config.get("last_full_check", "")
        if not last_str:
            return False
        try:
            last_dt = datetime.fromisoformat(last_str)
            return datetime.now() - last_dt >= timedelta(days=3)
        except Exception:
            return False

    def periodic_3day_check_loop(self):
        if not self.is_testing and self.is_3_days_passed():
            self.log("Прошло 3 дня с последней полной проверки. Запускаю плановый тест...", "info")
            self.start_background_check(force_full=True)
        # Проверяем таймер каждый час
        self.after(3600 * 1000, self.periodic_3day_check_loop)

    def is_autostart_enabled(self):
        res = subprocess.run(
            ["schtasks", "/Query", "/TN", TASK_NAME],
            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW
        )
        return res.returncode == 0

    def refresh_autostart_ui(self):
        enabled = self.is_autostart_enabled()
        if enabled:
            self.autostart_btn.configure(text="Автозапуск: ВКЛ", fg_color=("#dcfce7", "#14532d"), text_color=("#166534", "#4ade80"))
        else:
            self.autostart_btn.configure(text="Автозапуск: ВЫКЛ", fg_color=("#e5e7eb", "#1e1e24"), text_color=("#111827", "#f3f4f6"))

    def toggle_autostart_action(self):
        if self.is_autostart_enabled():
            subprocess.run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            self.log("Автозапуск с Windows отключён.", "info")
        else:
            if getattr(sys, "frozen", False):
                cmd = f'"{sys.executable}" --minimized'
            else:
                py_exe = sys.executable.replace("python.exe", "pythonw.exe")
                if not os.path.exists(py_exe):
                    py_exe = sys.executable
                cmd = f'"{py_exe}" "{os.path.abspath(__file__)}" --minimized'

            res = subprocess.run(
                ["schtasks", "/Create", "/TN", TASK_NAME, "/TR", cmd, "/SC", "ONLOGON", "/RL", "HIGHEST", "/F"],
                capture_output=True, encoding="cp866", errors="ignore", creationflags=subprocess.CREATE_NO_WINDOW
            )
            if res.returncode == 0:
                self.log("Автозапуск с Windows включён (с правами админа и стартом в трей).", "ok")
            else:
                self.log(f"Ошибка настройки автозапуска: {res.stderr or res.stdout}", "err")
        self.refresh_autostart_ui()
    def start_instance_listener(self):
        def _listen():
            try:
                srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                srv.bind(("127.0.0.1", 0))
                srv.listen(5)
                port = srv.getsockname()[1]
                with open(PORT_FILE, "w") as f:
                    f.write(str(port))

                while True:
                    conn, _ = srv.accept()
                    with conn:
                        if conn.recv(64) == b"ZAPRET_SHOW_WINDOW":
                            self.show_from_tray()
            except Exception:
                pass

        threading.Thread(target=_listen, daemon=True).start()

    def update_status_loop(self):
        running = self.controller.is_winws_running()
        if running:
            self.status_badge.configure(text="● winws.exe активен", text_color="#4ade80")
        else:
            self.status_badge.configure(text="● winws.exe остановлен", text_color="#f87171")
        self.after(2000, self.update_status_loop)

    def clear_log(self):
        self.log_box.delete("1.0", "end")

    def log(self, text, tag=None):
        timestamp = datetime.now().strftime("%H:%M:%S")
        if tag is None:
            low = text.lower()
            if "успех" in low or "добавлено" in low or "установлено" in low:
                tag = "ok"
            elif "ошибка" in low or "сбой" in low or "не стартовал" in low or "пропал" in low:
                tag = "err"
            elif "тестирую" in low or "запуск" in low or "применяю" in low:
                tag = "info"
        self.after(0, lambda: self._append_log(timestamp, text, tag))

    def _append_log(self, timestamp, text, tag):
        self.log_box.insert("end", f"[{timestamp}] ", "time")
        if tag:
            self.log_box.insert("end", f"{text}\n", tag)
        else:
            self.log_box.insert("end", f"{text}\n")
        self.log_box.see("end")

    def toggle_theme(self):
        mode = "dark" if self.theme_switch.get() else "light"
        ctk.set_appearance_mode(mode)
        self.config["theme"] = mode
        self.save_config()

    def save_auto_apply(self):
        self.config["auto_apply"] = self.auto_apply_var.get()
        self.save_config()

    def select_zapret_folder(self):
        folder = filedialog.askdirectory(title="Выберите папку с Zapret от Flowseal")
        if folder:
            self.config["zapret_dir"] = folder
            self.save_config()
            self.dir_label.configure(text=folder)
            self.refresh_strategies_list()

    def refresh_strategies_list(self):
        strategies = self.controller.get_strategies()
        if strategies:
            self.strategy_menu.configure(values=strategies)
            curr = self.config.get("current_strategy")
            if curr not in strategies:
                curr = strategies[0]
                self.config["current_strategy"] = curr
                self.save_config()
            self.strategy_var.set(curr)
            self.log(f"Найдено стратегий: {len(strategies)}", "info")
        else:
            self.strategy_menu.configure(values=["Стратегии не найдены"])
            self.log("Ошибка: файлы general*.bat не найдены в выбранной папке.", "err")

    def on_manual_strategy_select(self, choice):
        self.config["current_strategy"] = choice
        self.save_config()
        self.log(f"Выбрана стратегия: {choice}", "info")
        self.start_background_check(force_full=False)

    def add_domain_action(self):
        domain = self.domain_entry.get()
        ok, msg = self.controller.add_domain_to_list(domain)
        self.log(msg, "ok" if ok else "err")
        if ok:
            self.domain_entry.delete(0, "end")
            curr = self.config.get("current_strategy")
            if curr:
                self.log(f"Перезапуск {curr}...", "info")
                threading.Thread(target=self.controller.start_strategy, args=(curr,), daemon=True).start()

    def install_service_action(self):
        curr = self.config.get("current_strategy")
        if not curr:
            self.log("Сначала выберите стратегию.", "err")
            return
        self.log(f"Установка {curr} в Service Manager...", "info")

        def _worker():
            ok, msg = self.controller.install_to_service_manager(curr)
            self.log(msg, "ok" if ok else "err")

        threading.Thread(target=_worker, daemon=True).start()

    def request_stop_test(self):
        if self.is_testing:
            self.stop_requested = True
            self.stop_btn.configure(state="disabled")
            self.log("Остановка тестирования пользователем...", "err")

    def start_background_check(self, force_full=False):
        if self.is_testing:
            return
        self.is_testing = True
        self.stop_requested = False
        self.check_btn.configure(state="disabled")
        self.full_test_btn.configure(state="disabled")
        self.strategy_menu.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.progress_bar.set(0)
        threading.Thread(target=self._run_check_worker, args=(force_full,), daemon=True).start()

    def _run_check_worker(self, force_full):
        try:
            strategies = self.controller.get_strategies()
            if not strategies:
                self.log("Невозможно запустить тест: папка Zapret не настроена.", "err")
                return

            curr = self.config.get("current_strategy") or strategies[0]
            urls = self.tester.load_targets_from_zapret(self.config.get("zapret_dir", ""), self.config["test_urls"])

            if not force_full:
                self.log(f"Запуск и проверка: {curr}...", "info")
                self.after(0, lambda: self.progress_bar.set(0.3))
                started = self.controller.start_strategy(curr)
                if not started:
                    self.log(f"ОШИБКА запуска {curr}: {self.controller.last_error}", "err")

                self.after(0, lambda: self.progress_bar.set(0.7))
                res = self.tester.run_tests(urls)
                self.after(0, lambda: self.progress_bar.set(1.0))

                if not res["internet_ok"]:
                    self.log("Нет базового подключения к интернету (ya.ru недоступен).", "err")
                    return

                if res["passed"] == res["total"]:
                    self.log(f"УСПЕХ: {curr} работает ({res['passed']}/{res['total']}) | Пинг: {res['avg_ping']} мс", "ok")
                    if not self.config.get("last_full_check"):
                        self.config["last_full_check"] = datetime.now().isoformat()
                        self.save_config()
                    return
                else:
                    failed = [r["name"] for r in res["results"] if not r["ok"]]
                    self.log(f"Сбой ({', '.join(failed)}). Запускаю подбор рабочей стратегии...", "err")

            results_table = []
            total_strats = len(strategies)
            for idx, strat in enumerate(strategies, start=1):
                if self.stop_requested:
                    break

                self.log(f"[{idx}/{total_strats}] Тестирую: {strat}...", "info")
                self.after(0, lambda i=idx, t=total_strats: self.full_test_btn.configure(text=f"Проверка [{i}/{t}]..."))
                self.after(0, lambda p=(idx - 1) / total_strats: self.progress_bar.set(p))

                started = self.controller.start_strategy(strat)
                if not started:
                    self.log(f" -> {strat}: winws.exe не стартовал", "err")
                    results_table.append((strat, {"passed": 0, "total": len(urls), "avg_ping": 9999}))
                    continue

                res = self.tester.run_tests(urls)
                if not res["internet_ok"]:
                    self.log("Интернет пропал во время теста. Остановка.", "err")
                    return

                tag = "ok" if res["passed"] == res["total"] else None
                self.log(f" -> {strat}: {res['passed']}/{res['total']} раб. | Пинг: {res['avg_ping']} мс", tag)
                results_table.append((strat, res))
                self.after(0, lambda p=idx / total_strats: self.progress_bar.set(p))

            if not results_table:
                return

            results_table.sort(key=lambda x: (-x[1]["passed"], x[1]["avg_ping"]))
            best_strat, best_res = results_table[0]

            self.config["last_full_check"] = datetime.now().isoformat()
            self.save_config()

            if self.config.get("auto_apply", True):
                self.log(f"Применяю лучшую: {best_strat}", "ok")
                self.controller.start_strategy(best_strat)
                self.config["current_strategy"] = best_strat
                self.save_config()
                self.after(0, lambda: self.strategy_var.set(best_strat))

            self.after(0, lambda: open_report_window(self, best_strat, best_res, results_table))

        finally:
            self.is_testing = False
            self.stop_requested = False
            self.after(0, lambda: self.check_btn.configure(state="normal"))
            self.after(0, lambda: self.full_test_btn.configure(state="normal", text="Подобрать лучшую (Тест всех)"))
            self.after(0, lambda: self.strategy_menu.configure(state="normal"))
            self.after(0, lambda: self.stop_btn.configure(state="disabled"))

    def setup_tray(self):
        menu = pystray.Menu(
            pystray.MenuItem("Открыть окно", self.show_from_tray, default=True),
            pystray.MenuItem("Проверить сейчас", lambda: self.start_background_check(force_full=False)),
            pystray.MenuItem("Полный подбор стратегий", lambda: self.start_background_check(force_full=True)),
            pystray.MenuItem("Выход", self.quit_app)
        )
        self.tray_icon = pystray.Icon("zapret_manager", create_tray_icon(), "Zapret Auto-Manager", menu)
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def hide_to_tray(self):
        self.withdraw()

    def show_from_tray(self):
        self.after(0, self.deiconify)
        self.after(0, self.lift)
        self.after(0, self.focus_force)

    def quit_app(self):
        self.tray_icon.stop()
        if os.path.exists(PORT_FILE):
            try:
                os.remove(PORT_FILE)
            except Exception:
                pass
        self.destroy()
        sys.exit(0)

if __name__ == "__main__":
    minimized = "--minimized" in sys.argv

    if not is_admin():
        args_str = f'"{os.path.abspath(__file__)}"' + (" --minimized" if minimized else "")
        ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, args_str, None, 1)
        sys.exit(0)

    if check_already_running():
        sys.exit(0)

    app = ZapretManagerApp(start_minimized=minimized)
    app.mainloop()
