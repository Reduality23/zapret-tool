import os
import sys
import json
import socket
import ctypes
import threading
import subprocess
import time
from datetime import datetime, timedelta
from version import APP_VERSION
import webview
from PIL import Image, ImageDraw
import pystray
import re

from zapret_core import ZapretController, NetworkTester, TrafficSniffer

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
    RESOURCE_DIR = sys._MEIPASS
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    RESOURCE_DIR = BASE_DIR

CONFIG_FILE = os.path.join(BASE_DIR, "zapret_manager_config.json")
PORT_FILE = os.path.join(BASE_DIR, ".instance_port")
MUTEX_NAME = "Global\\ZapretAutoManager_SingleInstance_Mutex"
TASK_NAME = "ZapretAutoManagerStartup"
_APP_MUTEX = None

DEFAULT_CONFIG = {
    "zapret_dir": "",
    "current_strategy": "",
    "favorites": [],
    "game_mode_pause": True,
    "last_full_check": "",
    "check_updates": True,
    "ping_ttl_minutes": 30,
    "auto_apply": True,
    "strategy_stats": {},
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

class WebApi:
    def __init__(self, app):
        self._app = app

    def get_init_state(self):
        try:
            username = os.getlogin()
        except Exception:
            username = os.environ.get("USERNAME", "Пользователь")

        strats = self._app.controller.get_strategies()
        tags_map = {s: self._app.controller.get_strategy_tags(s) for s in strats}
        detect_conf = self._app.config.get("detect_conflicts", True)

        return {
            "username": username,
            "app_version": APP_VERSION,
            "theme": self._app.config.get("theme", "amoled"),
            "zapret_dir": self._app.config.get("zapret_dir", ""),
            "current_strategy": self._app.config.get("current_strategy", ""),
            "auto_apply": self._app.config.get("auto_apply", True),
            "autostart": self._app.is_autostart_enabled(),
            "check_updates": self._app.config.get("check_updates", True),
            "ping_ttl_minutes": self._app.config.get("ping_ttl_minutes", 30),
            "detect_conflicts": detect_conf,
            "game_filter": self._app.controller.get_game_filter_status(),
            "ipset_mode": self._app.controller.get_ipset_status(),
            "strategies": strats,
            "strategy_tags": tags_map,
            "game_mode_pause": self._app.config.get("game_mode_pause", True),
            "favorites": self._app.config.get("favorites", []),
            "conflicts": self._app.controller.detect_conflicts() if detect_conf else [],
            "stats": self._app.config.get("strategy_stats", {}),
            "running": self._app.controller.is_winws_running(),
            "logs": self._app.logs[-100:]
        }


    def set_detect_conflicts(self, val):
        self._app.config["detect_conflicts"] = bool(val)
        self._app.save_config()
        if not val:
            self._app._js("window.onConflictsUpdate && window.onConflictsUpdate([])")
        return True


    def set_check_updates(self, val):
        self._app.config["check_updates"] = bool(val)
        self._app.save_config()
        return True

    def set_ping_ttl(self, minutes):
        self._app.config["ping_ttl_minutes"] = int(minutes)
        self._app.save_config()
        return True
    
    def set_game_mode_pause(self, val):
        self._app.config["game_mode_pause"] = bool(val)
        self._app.save_config()
        return True

    def test_single_domain(self, domain):
        return self._app.controller.diagnose_domain(domain)



    def select_folder(self):
        if not self._app.window:
            return self.get_init_state()
        result = self._app.window.create_file_dialog(webview.FOLDER_DIALOG)
        if result and len(result) > 0:
            folder = result[0]
            self._app.config["zapret_dir"] = folder
            strats = self._app.controller.get_strategies()
            if strats and self._app.config.get("current_strategy") not in strats:
                self._app.config["current_strategy"] = strats[0]
            self._app.save_config()
            self._app.log(f"Выбрана папка: {folder} (стратегий: {len(strats)})", "info", toast=True)
        return self.get_init_state()

    def select_strategy(self, bat_name):
        self._app.config["current_strategy"] = bat_name
        self._app.save_config()
        self._app.log(f"Выбрана стратегия: {bat_name}", "info")
        self._app.start_check(force_full=False)
        return True
    
    def install_flowseal_update(self, zip_url):
        self._app.log("Скачивание и установка обновления Flowseal...", "info", toast=True)
        def _w():
            ok, msg = self._app.controller.update_flowseal_build(zip_url)
            self._app.log(msg, "ok" if ok else "err", toast=True)
            if ok:
                curr = self._app.config.get("current_strategy")
                if curr:
                    self._app.controller.start_strategy(curr, sync_service=True)
                self._app._js("window.onFlowsealUpdated && window.onFlowsealUpdated()")
        threading.Thread(target=_w, daemon=True).start()


    def stop_bypass(self):
        def _w():
            self._app.controller.stop_zapret()
            self._app.log("Обход DPI полностью остановлен.", "err", toast=True)
        threading.Thread(target=_w, daemon=True).start()
        return True

    def toggle_game_filter(self, enabled):
        ok = self._app.controller.set_game_filter(bool(enabled))
        if ok:
            state_txt = "включён" if enabled else "выключен"
            self._app.log(f"Game Filter {state_txt}. Перезапуск...", "info", toast=True)
            curr = self._app.config.get("current_strategy")
            if curr and self._app.controller.is_winws_running():
                threading.Thread(target=self._app.controller.start_strategy, args=(curr, True), daemon=True).start()
        return self._app.controller.get_game_filter_status()

    def set_ipset(self, mode):
        ok = self._app.controller.set_ipset_mode(mode)
        if ok:
            self._app.log(f"Режим IPSet изменён на: {mode}", "info", toast=True)
            curr = self._app.config.get("current_strategy")
            if curr and self._app.controller.is_winws_running():
                threading.Thread(target=self._app.controller.start_strategy, args=(curr, True), daemon=True).start()
        return self._app.controller.get_ipset_status()

    def set_auto_apply(self, val):
        self._app.config["auto_apply"] = bool(val)
        self._app.save_config()
        return True

    def toggle_autostart(self):
        self._app.toggle_autostart()
        return self._app.is_autostart_enabled()
    def install_service(self):
        curr = self._app.config.get("current_strategy")
        if not curr:
            self._app.log("Сначала выберите стратегию.", "err", toast=True)
            return
        self._app.log(f"Установка {curr} в Service Manager...", "info")
        def _w():
            ok, msg = self._app.controller.install_to_service_manager(curr)
            self._app.log(msg, "ok" if ok else "err", toast=True)
        threading.Thread(target=_w, daemon=True).start()

    def check_updates(self):
        def _w():
            res = self._app.controller.check_flowseal_updates()
            if res.get("ok"):
                if res["latest"] and res["latest"] != res["local"]:
                    self._app.log(f"Доступна новая версия Zapret: v{res['latest']} (у вас v{res['local']})", "ok", toast=True)
                else:
                    self._app.log(f"У вас актуальная версия Zapret (v{res['local']})", "info", toast=True)
            else:
                self._app.log("Не удалось проверить обновления на GitHub.", "err", toast=True)
        threading.Thread(target=_w, daemon=True).start()

    def run_single_check(self):
        self._app.start_check(force_full=False)

    def run_full_check(self):
        self._app.start_check(force_full=True)
        
    def toggle_favorite(self, bat_name):
        favs = self._app.config.setdefault("favorites", [])
        if bat_name in favs:
            favs.remove(bat_name)
        else:
            favs.append(bat_name)
        self._app.save_config()
        return favs


    def stop_check(self):
        self._app.stop_requested = True
        self._app.log("Остановка тестирования пользователем...", "err", toast=True)

    def add_domain(self, domain):
        ok, msg = self._app.controller.add_domain_to_list(domain)
        self._app.log(msg, "ok" if ok else "err", toast=True)
        if ok and self._app.config.get("current_strategy"):
            curr = self._app.config["current_strategy"]
            threading.Thread(target=self._app.controller.start_strategy, args=(curr, True), daemon=True).start()
        return ok

    def get_user_domains(self):
        z_dir = self._app.config.get("zapret_dir", "")
        p = os.path.join(z_dir, "lists", "list-general-user.txt")
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8", errors="ignore") as f:
                return f.read()
        return ""

    def save_user_domains(self, text):
        z_dir = self._app.config.get("zapret_dir", "")
        p = os.path.join(z_dir, "lists", "list-general-user.txt")
        if not os.path.exists(os.path.dirname(p)):
            return False
        with open(p, "w", encoding="utf-8") as f:
            f.write(text.strip() + "\n")
        self._app.log("Список доменов сохранён.", "ok", toast=True)
        curr = self._app.config.get("current_strategy")
        if curr:
            threading.Thread(target=self._app.controller.start_strategy, args=(curr, True), daemon=True).start()
        return True

    def get_targets_text(self):
        z_dir = self._app.config.get("zapret_dir", "")
        p = os.path.join(z_dir, "utils", "targets.txt")
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8", errors="ignore") as f:
                return f.read()
        return ""

    def save_targets_text(self, text):
        z_dir = self._app.config.get("zapret_dir", "")
        p = os.path.join(z_dir, "utils", "targets.txt")
        if not os.path.exists(os.path.dirname(p)):
            return False
        with open(p, "w", encoding="utf-8") as f:
            f.write(text.strip() + "\n")
        self._app.log("Список целей проверки (targets.txt) сохранён.", "ok", toast=True)
        return True

    def clear_logs(self):
        self._app.logs.clear()

    def minimize_win(self):
        if self._app.window:
            self._app.window.minimize()

    def toggle_maximize(self):
        if not self._app.window:
            return
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW(None, "Zapret Auto-Manager")
            if not hwnd:
                raise RuntimeError("HWND not found")

            GWL_STYLE = -16
            WS_CAPTION = 0x00C00000
            WS_THICKFRAME = 0x00040000
            WS_MAXIMIZEBOX = 0x00010000
            WS_MAXIMIZE = 0x01000000
            WM_SYSCOMMAND = 0x0112
            SC_MAXIMIZE = 0xF030
            SC_RESTORE = 0xF120
            SWP_FLAGS = 0x0002 | 0x0001 | 0x0004 | 0x0020

            is_zoomed = bool(user32.IsZoomed(hwnd))
            base_style = user32.GetWindowLongW(hwnd, GWL_STYLE) & ~WS_MAXIMIZE
            temp_style = base_style | WS_CAPTION | WS_THICKFRAME | WS_MAXIMIZEBOX
            if is_zoomed:
                temp_style |= WS_MAXIMIZE
            user32.SetWindowLongW(hwnd, GWL_STYLE, temp_style)

            if is_zoomed:
                user32.SendMessageW(hwnd, WM_SYSCOMMAND, SC_RESTORE, 0)
                user32.SetWindowLongW(hwnd, GWL_STYLE, base_style)
            else:
                user32.SendMessageW(hwnd, WM_SYSCOMMAND, SC_MAXIMIZE, 0)
                user32.SetWindowLongW(hwnd, GWL_STYLE, base_style | WS_MAXIMIZE)

            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_FLAGS)
        except Exception:
            if getattr(self._app, "_is_maximized", False):
                self._app.window.restore()
                self._app._is_maximized = False
            else:
                self._app.window.maximize()
                self._app._is_maximized = True
                
    def move_win(self, x, y):
        if self._app.window:
            self._app.window.move(int(x), int(y))

    def restore_at_cursor(self, cursor_x, cursor_y):
        if not self._app.window:
            return
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW(None, "Zapret Auto-Manager")
            if hwnd:
                GWL_STYLE = -16
                WS_MAXIMIZE = 0x01000000
                style = user32.GetWindowLongW(hwnd, GWL_STYLE) & ~WS_MAXIMIZE
                user32.SetWindowLongW(hwnd, GWL_STYLE, style)
                user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0004 | 0x0020)
        except Exception:
            pass
        w, h = 960, 680
        new_x = max(0, int(cursor_x - w // 2))
        new_y = max(0, int(cursor_y - 18))
        self._app.window.resize(w, h)
        self._app.window.move(new_x, new_y)
        return {"x": new_x, "y": new_y}


                
    def start_drag(self):
        if not self._app.window:
            return
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW(None, "Zapret Auto-Manager")
            if not hwnd:
                return

            GWL_STYLE = -16
            WS_CAPTION = 0x00C00000
            WS_THICKFRAME = 0x00040000
            WS_MAXIMIZEBOX = 0x00010000
            WS_MAXIMIZE = 0x01000000
            WM_NCLBUTTONDOWN = 0x00A1
            HTCAPTION = 2
            SWP_FLAGS = 0x0002 | 0x0001 | 0x0004 | 0x0020

            is_zoomed = bool(user32.IsZoomed(hwnd))
            base_style = user32.GetWindowLongW(hwnd, GWL_STYLE) & ~WS_MAXIMIZE

            # Временно даём окну системные флаги, чтобы Windows сама отработала Aero Snap и выход из полного экрана
            temp_style = base_style | WS_CAPTION | WS_THICKFRAME | WS_MAXIMIZEBOX
            if is_zoomed:
                temp_style |= WS_MAXIMIZE
            user32.SetWindowLongW(hwnd, GWL_STYLE, temp_style)

            user32.ReleaseCapture()
            user32.SendMessageW(hwnd, WM_NCLBUTTONDOWN, HTCAPTION, 0)

            # После отпускания мыши фиксируем итоговое состояние окна
            now_zoomed = bool(user32.IsZoomed(hwnd))
            user32.SetWindowLongW(hwnd, GWL_STYLE, base_style | (WS_MAXIMIZE if now_zoomed else 0))
            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_FLAGS)
        except Exception:
            pass
        


    def native_resize(self, edge):
        if not self._app.window:
            return
        edge_map = {
            "left": 10,        # HTLEFT
            "right": 11,       # HTRIGHT
            "top": 12,         # HTTOP
            "top-left": 13,    # HTTOPLEFT
            "top-right": 14,   # HTTOPRIGHT
            "bottom": 15,      # HTBOTTOM
            "bottom-left": 16, # HTBOTTOMLEFT
            "bottom-right": 17 # HTBOTTOMRIGHT
        }
        ht = edge_map.get(edge)
        if not ht:
            return
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW(None, "Zapret Auto-Manager")
            if not hwnd or user32.IsZoomed(hwnd):
                return

            cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
            win_tid = user32.GetWindowThreadProcessId(hwnd, None)
            if cur_tid != win_tid:
                user32.AttachThreadInput(cur_tid, win_tid, True)
            user32.ReleaseCapture()
            if cur_tid != win_tid:
                user32.AttachThreadInput(cur_tid, win_tid, False)

            user32.SendMessageW(hwnd, 0x00A1, ht, 0)  # WM_NCLBUTTONDOWN
        except Exception:
            pass



    def native_drag(self):
        if not self._app.window:
            return
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW(None, "Zapret Auto-Manager")
            if not hwnd:
                return

            GWL_STYLE = -16
            WS_CAPTION = 0x00C00000
            WS_THICKFRAME = 0x00040000
            WS_MAXIMIZEBOX = 0x00010000
            WS_MAXIMIZE = 0x01000000
            WM_NCLBUTTONDOWN = 0x00A1
            HTCAPTION = 2
            SWP_FLAGS = 0x0002 | 0x0001 | 0x0004 | 0x0020

            is_zoomed = bool(user32.IsZoomed(hwnd))
            base_style = user32.GetWindowLongW(hwnd, GWL_STYLE) & ~WS_MAXIMIZE

            # Даём окну системные стили на время перетаскивания, чтобы Windows включила Aero Snap
            temp_style = base_style | WS_CAPTION | WS_THICKFRAME | WS_MAXIMIZEBOX
            if is_zoomed:
                temp_style |= WS_MAXIMIZE
            user32.SetWindowLongW(hwnd, GWL_STYLE, temp_style)

            # Отпускаем захват мыши у WebView2 и передаём управление Windows
            cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
            win_tid = user32.GetWindowThreadProcessId(hwnd, None)
            if cur_tid != win_tid:
                user32.AttachThreadInput(cur_tid, win_tid, True)
            user32.ReleaseCapture()
            if cur_tid != win_tid:
                user32.AttachThreadInput(cur_tid, win_tid, False)

            user32.SendMessageW(hwnd, WM_NCLBUTTONDOWN, HTCAPTION, 0)

            # Возвращаем frameless-вид после завершения движения
            now_zoomed = bool(user32.IsZoomed(hwnd))
            user32.SetWindowLongW(hwnd, GWL_STYLE, base_style | (WS_MAXIMIZE if now_zoomed else 0))
            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_FLAGS)
        except Exception:
            pass


    def set_theme(self, theme_name):
        self._app.config["theme"] = theme_name
        self._app.save_config()
        return True


    def resize_win(self, w, h):
        if self._app.window:
            self._app.window.resize(int(w), int(h))

    def hide_to_tray(self):
        if self._app.window:
            self._app._hidden_at = time.time()
            self._app.window.hide()

class BackendApp:
    def __init__(self, start_minimized=False):
        self.config = self.load_config()
        self.config["strategy_stats"] = {}  # Всегда начинаем сессию с чистого списка без вчерашнего пинга
        self.controller = ZapretController(self.config)
        self.tester = NetworkTester()
        self.is_testing = False
        self.stop_requested = False
        self.logs = []
        self.window = None
        self.start_minimized = start_minimized
        self._is_maximized = False

        self.sniffer = TrafficSniffer(
            controller=self.controller,
            get_current_strategy_cb=lambda: self.config.get("current_strategy"),
            log_cb=self.log,
            is_testing_cb=lambda: self.is_testing
        )
        
        
        
    def show_window(self):
        if not self.window:
            return
        hidden_at = getattr(self, "_hidden_at", None)
        ttl_min = int(self.config.get("ping_ttl_minutes", 30))
        if hidden_at and ttl_min >= 0 and (time.time() - hidden_at > ttl_min * 60):
            self.config["strategy_stats"] = {}
            self.save_config()
            self._js("window.onStatsUpdated && window.onStatsUpdated({})")

        self._hidden_at = None
        self.window.show()
        self.window.restore()


    def load_config(self):
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    d = json.load(f)
                    for k, v in DEFAULT_CONFIG.items():
                        d.setdefault(k, v)
                    return d
            except Exception:
                pass
        return DEFAULT_CONFIG.copy()

    def save_config(self):
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(self.config, f, indent=4, ensure_ascii=False)

    def log(self, text, tag="info", toast=False):
        ts = datetime.now().strftime("%H:%M:%S")
        entry = {"time": ts, "text": text, "tag": tag, "toast": toast}
        self.logs.append(entry)
        self._js(f"window.onNewLog && window.onNewLog({json.dumps(entry, ensure_ascii=False)})")

    def _js(self, code):
        if self.window:
            try:
                self.window.evaluate_js(code)
            except Exception:
                pass

    def is_autostart_enabled(self):
        r = subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        return r.returncode == 0

    def toggle_autostart(self):
        if self.is_autostart_enabled():
            subprocess.run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            self.log("Автозапуск с Windows отключён.", "info", toast=True)
        else:
            if getattr(sys, "frozen", False):
                cmd = f'"{sys.executable}" --minimized'
            else:
                py_exe = sys.executable.replace("python.exe", "pythonw.exe")
                if not os.path.exists(py_exe):
                    py_exe = sys.executable
                cmd = f'"{py_exe}" "{os.path.abspath(__file__)}" --minimized'
            r = subprocess.run(
                ["schtasks", "/Create", "/TN", TASK_NAME, "/TR", cmd, "/SC", "ONLOGON", "/RL", "HIGHEST", "/F"],
                capture_output=True, encoding="cp866", errors="ignore", creationflags=subprocess.CREATE_NO_WINDOW
            )
            if r.returncode == 0:
                self.log("Автозапуск включён (с правами админа и стартом в трей).", "ok", toast=True)
            else:
                self.log(f"Ошибка автозапуска: {r.stderr or r.stdout}", "err", toast=True)

    def start_check(self, force_full=False):
        if self.is_testing:
            return
        self.is_testing = True
        self.stop_requested = False
        self._js("window.onTestState && window.onTestState(true, 0, '')")
        threading.Thread(target=self._check_worker, args=(force_full,), daemon=True).start()

    def _check_worker(self, force_full):
        try:
            strats = self.controller.get_strategies()
            if not strats:
                self.log("Папка Zapret не настроена или стратегии не найдены.", "err", toast=True)
                return

            curr = self.config.get("current_strategy") or strats[0]
            urls = self.tester.load_targets_from_zapret(self.config.get("zapret_dir", ""), self.config["test_urls"])
            stats_map = self.config.setdefault("strategy_stats", {})

            if not force_full:
                self.log(f"Проверка стратегии: {curr}...", "info")
                self._js("window.onTestState && window.onTestState(true, 35, 'Запуск...')")
                if not self.controller.start_strategy(curr, sync_service=True):
                    self.log(f"Ошибка запуска {curr}: {self.controller.last_error}", "err", toast=True)

                self._js("window.onTestState && window.onTestState(true, 70, 'Тест сети...')")
                res = self.tester.run_tests(urls, check_base_net=True)
                self._js("window.onTestState && window.onTestState(true, 100, '')")

                if not res["internet_ok"]:
                    self.log("Нет базового подключения к интернету (ya.ru).", "err", toast=True)
                    return

                stats_map[curr] = {"passed": res["passed"], "total": res["total"], "ping": res["avg_ping"], "results": res["results"]}
                self.save_config()
                self._js(f"window.onStatsUpdated && window.onStatsUpdated({json.dumps(stats_map, ensure_ascii=False)})")


                if res["passed"] == res["total"]:
                    self.log(f"УСПЕХ: {curr} ({res['passed']}/{res['total']}) | Пинг: {res['avg_ping']} мс", "ok", toast=True)
                    if not self.config.get("last_full_check"):
                        self.config["last_full_check"] = datetime.now().isoformat()
                        self.save_config()
                    return
                failed = [x["name"] for x in res["results"] if not x["ok"]]
                self.log(f"Сбой ({', '.join(failed)}). Запускаю полный подбор...", "err", toast=True)
            else:
                # Проверяем базовый интернет один раз перед началом полного перебора
                base_chk = self.tester.run_tests([], check_base_net=True)
                if not base_chk["internet_ok"]:
                    self.log("Нет базового подключения к интернету (ya.ru).", "err", toast=True)
                    return

            table = []
            total = len(strats)
            for idx, s in enumerate(strats, start=1):
                if self.stop_requested:
                    break
                pct = round(((idx - 1) / total) * 100)
                self._js(f"window.onTestState && window.onTestState(true, {pct}, '[{idx}/{total}] {s}')")
                self.log(f"[{idx}/{total}] Тестирую: {s}...", "info")

                if not self.controller.start_strategy(s, sync_service=False):
                    self.log(f" -> {s}: winws.exe не стартовал", "err")
                    stats_map[s] = {"passed": 0, "total": len(urls), "ping": 9999, "results": []}
                    table.append({"strategy": s, "passed": 0, "total": len(urls), "avg_ping": 9999, "results": []})
                    self._js(f"window.onStatsUpdated && window.onStatsUpdated({json.dumps(stats_map, ensure_ascii=False)})")
                    continue

                res = self.tester.run_tests(urls, check_base_net=False)
                tag = "ok" if res["passed"] == res["total"] else "info"
                self.log(f" -> {s}: {res['passed']}/{res['total']} раб. | Пинг: {res['avg_ping']} мс", tag)

                stats_map[s] = {"passed": res["passed"], "total": res["total"], "ping": res["avg_ping"], "results": res["results"]}
                table.append({"strategy": s, "passed": res["passed"], "total": res["total"], "avg_ping": res["avg_ping"], "results": res["results"]})
                self._js(f"window.onStatsUpdated && window.onStatsUpdated({json.dumps(stats_map, ensure_ascii=False)})")


            if not table:
                return

            table.sort(key=lambda x: (-x["passed"], x["avg_ping"]))
            best = table[0]
            self.config["last_full_check"] = datetime.now().isoformat()
            self.save_config()
            self._js(f"window.onStatsUpdated && window.onStatsUpdated({json.dumps(stats_map, ensure_ascii=False)})")

            if self.config.get("auto_apply", True):
                self.log(f"Применяю лучшую: {best['strategy']}", "ok", toast=True)
                self.controller.start_strategy(best["strategy"], sync_service=True)
                self.config["current_strategy"] = best["strategy"]
                self.save_config()

            payload = json.dumps({"best": best, "table": table, "current": self.config["current_strategy"]}, ensure_ascii=False)
            self._js(f"window.onReportReady && window.onReportReady({payload})")

        finally:
            self.is_testing = False
            self.stop_requested = False
            self._js("window.onTestState && window.onTestState(false, 0, '')")

    def background_loops(self):
        def _loop():
            while True:
                running = self.controller.is_winws_running()
                self._js(f"window.onStatusUpdate && window.onStatusUpdate({'true' if running else 'false'})")

                if self.config.get("detect_conflicts", True):
                    conflicts = self.controller.detect_conflicts()
                    self._js(f"window.onConflictsUpdate && window.onConflictsUpdate({json.dumps(conflicts, ensure_ascii=False)})")
                else:
                    self._js("window.onConflictsUpdate && window.onConflictsUpdate([])")

                last_str = self.config.get("last_full_check", "")
                if last_str and not self.is_testing:
                    try:
                        if datetime.now() - datetime.fromisoformat(last_str) >= timedelta(days=3):
                            if self.config.get("game_mode_pause", True):
                                in_game, _ = self.controller.is_game_or_fullscreen_active()
                                if in_game:
                                    continue
                            self.log("Прошло 3 дня. Плановый подбор стратегий...", "info")
                            self.start_check(force_full=True)
                    except Exception:
                        pass


    def start_instance_listener(self):
        def _listen():
            try:
                srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                srv.bind(("127.0.0.1", 0))
                srv.listen(5)
                with open(PORT_FILE, "w") as f:
                    f.write(str(srv.getsockname()[1]))
                while True:
                    conn, _ = srv.accept()
                    with conn:
                        if conn.recv(64) == b"ZAPRET_SHOW_WINDOW" and self.window:
                            self.window.show()
                            self.window.restore()
            except Exception:
                pass
        threading.Thread(target=_listen, daemon=True).start()

    def check_all_updates_silent(self):
        
        if not self.config.get("check_updates", True):
            return

        def _worker():
            import urllib.request
            updates = []
            # 1. Проверяем обновления самой утилиты (Reduality23/zapret-tool)
            try:
                req = urllib.request.Request(
                    "https://api.github.com/repos/Reduality23/zapret-tool/releases/latest",
                    headers={"User-Agent": "ZapretAutoManager"}
                )
                with urllib.request.urlopen(req, timeout=4) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    latest_app = data.get("tag_name", "").lstrip("v")
                    def _ver_tuple(v):
                        nums = [int(x) for x in re.findall(r'\d+', str(v))]
                        while len(nums) < 3:
                            nums.append(0)
                        return tuple(nums[:3])

                    if latest_app and _ver_tuple(latest_app) > _ver_tuple(APP_VERSION):
                        updates.append({
                            "title": f"Доступно обновление Zapret Auto-Manager (v{latest_app})",
                            "url": data.get("html_url", "https://api.github.com/Reduality23/zapret-tool/releases")
                        })

            except Exception:
                pass

            # 2. Проверяем обновления сборки Flowseal
            if self.config.get("zapret_dir"):
                res = self.controller.check_flowseal_updates()
                if res.get("ok") and res.get("latest") and res.get("local") != "неизвестна" and res["latest"] != res["local"]:
                    updates.append({
                        "title": f"Вышла новая сборка Zapret от Flowseal: v{res['latest']} (у вас v{res['local']})",
                        "url": res["url"],
                        "zip_url": res.get("zip_url", "")
                    })


            if updates:
                payload = json.dumps(updates[0], ensure_ascii=False)
                self._js(f"window.onUpdateAvailable && window.onUpdateAvailable({payload})")

        threading.Thread(target=_worker, daemon=True).start()


    def setup_tray(self):
        try:
            uxtheme = ctypes.WinDLL("uxtheme.dll")
            uxtheme[135](2)  # SetPreferredAppMode(ForceDark) — включает тёмное контекстное меню Windows 10/11
            uxtheme[136]()   # FlushMenuThemes — применяет тёмную тему к меню трея
        except Exception:
            pass
        menu = pystray.Menu(

            pystray.MenuItem("Открыть окно", lambda: self.window and (self.window.show(), self.window.restore()), default=True),
            pystray.MenuItem("Проверить сейчас", lambda: self.start_check(force_full=False)),
            pystray.MenuItem("Полный подбор стратегий", lambda: self.start_check(force_full=True)),
            pystray.MenuItem("Выход", self.quit_app)
        )
        self.tray = pystray.Icon("zapret_manager", create_tray_icon(), "Zapret Auto-Manager", menu)
        threading.Thread(target=self.tray.run, daemon=True).start()

    def quit_app(self):
        self.tray.stop()
        self.config["strategy_stats"] = {}
        self.save_config()
        if os.path.exists(PORT_FILE):
            try:
                os.remove(PORT_FILE)
            except Exception:
                pass
        os._exit(0)
        
        
    def _wait_for_internet(self):
        if self.tester.check_base_internet():
            return True
        self.log("Сеть недоступна. Ожидание восстановления интернета...", "err", toast=True)
        self._js("window.onTestState && window.onTestState(true, 0, 'Ожидание интернета...')")
        while not self.stop_requested:
            time.sleep(3.0)
            if self.tester.check_base_internet():
                self.log("Интернет восстановлен! Продолжаю работу...", "ok", toast=True)
                time.sleep(1.0)
                return True
        return False



if __name__ == "__main__":
    minimized = "--minimized" in sys.argv
    if not is_admin():
        args_str = f'"{os.path.abspath(__file__)}"' + (" --minimized" if minimized else "")
        ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, args_str, None, 1)
        sys.exit(0)

    if check_already_running():
        sys.exit(0)

    app = BackendApp(start_minimized=minimized)
    api = WebApi(app)
    html_path = os.path.join(RESOURCE_DIR, "web", "index.html")

    win = webview.create_window(
        "Zapret Auto-Manager",
        url=html_path,
        js_api=api,
        width=960,
        height=680,
        min_size=(840, 600),
        resizable=True,
        frameless=True,
        easy_drag=False,
        background_color="#0b0b0e"
    )
    app.window = win

    def on_loaded():
        if minimized:
            win.hide()
        app.setup_tray()
        app.start_instance_listener()
        app.background_loops()
        if app.config.get("zapret_dir") and os.path.exists(app.config["zapret_dir"]):
            app.start_check(force_full=False)
        threading.Timer(6.0, app.sniffer.start).start()
        threading.Timer(4.0, app.check_all_updates_silent).start()


    win.events.loaded += on_loaded
    webview.start(debug=False)
