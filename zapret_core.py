import os
import re
import time
import glob
import json
import shlex
import shutil
import zipfile
import urllib.request
import threading
import subprocess
from concurrent.futures import ThreadPoolExecutor
import psutil
import socket
import ssl
import ctypes


class ZapretController:
    def __init__(self, config):
        self.config = config
        self.last_error = ""
        self._lock = threading.Lock()

    def get_strategies(self):
        z_dir = self.config.get("zapret_dir", "")
        if not z_dir or not os.path.exists(z_dir):
            return []
        pattern = os.path.join(z_dir, "general*.bat")
        files = [os.path.basename(f) for f in glob.glob(pattern) if not os.path.basename(f).startswith("_tmp_")]
        files.sort(key=lambda s: [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', s)])
        return files
    
    def is_game_or_fullscreen_active(self):
        # 1. Проверяем известные игровые процессы
        game_procs = {
            "cs2.exe", "csgo.exe", "dota2.exe", "valorant.exe", "valorant-win64-shipping.exe",
            "gta5.exe", "r5apex.exe", "pubg.exe", "tslgame.exe", "rustclient.exe",
            "escapefromtarkov.exe", "overwatch.exe", "fortniteclient-win64-shipping.exe",
            "worldoftanks.exe", "warthunder.exe", "aces.exe", "deadlock.exe", "helldivers2.exe",
            "cyberpunk2077.exe", "witcher3.exe", "eldenring.exe", "robloxplayerbeta.exe"
        }
        for proc in psutil.process_iter(["name"]):
            try:
                pname = (proc.info["name"] or "").lower()
                if pname in game_procs:
                    return True, pname
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        # 2. Проверяем, не развёрнуто ли чужое окно строго на весь экран монитора
        try:
            user32 = ctypes.windll.user32
            fg_hwnd = user32.GetForegroundWindow()
            my_hwnd = user32.FindWindowW(None, "Zapret Auto-Manager")
            if fg_hwnd and fg_hwnd != my_hwnd:
                class RECT(ctypes.Structure):
                    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]
                rect = RECT()
                if user32.GetWindowRect(fg_hwnd, ctypes.byref(rect)):
                    sw = user32.GetSystemMetrics(0)
                    sh = user32.GetSystemMetrics(1)
                    if rect.left <= 0 and rect.top <= 0 and rect.right >= sw and rect.bottom >= sh:
                        # Исключаем рабочий стол и проводник
                        buf = ctypes.create_unicode_buffer(256)
                        user32.GetClassNameW(fg_hwnd, buf, 256)
                        if buf.value not in ("Progman", "WorkerW", "Shell_TrayWnd"):
                            return True, "Полноэкранное приложение"
        except Exception:
            pass

        return False, ""

    def diagnose_domain(self, raw_domain):
        domain = raw_domain.strip().lower()
        domain = re.sub(r'^https?://', '', domain).split('/')[0].split(':')[0].strip()
        if not domain or "." not in domain:
            return {"ok": False, "status": "err", "title": "Некорректный домен", "advice": "Введите адрес вида example.com"}

        # Шаг 1: Проверка DNS
        try:
            ip_addr = socket.gethostbyname(domain)
        except Exception:
            return {
                "ok": False, "status": "err", "domain": domain,
                "title": "Ошибка DNS (домен не найден)",
                "advice": "Проверьте правильность написания домена или включите безопасный DNS (DoH) в браузере / Windows."
            }

        # Шаг 2: Проверка прямого HTTPS/TLS через текущую стратегию (curl)
        curl_ok, ping_ms = NetworkTester.check_url_curl(f"https://{domain}")
        if curl_ok:
            return {
                "ok": True, "status": "ok", "domain": domain,
                "title": f"Сайт доступен ({ip_addr} • {ping_ms} мс)",
                "advice": "Текущая стратегия успешно открывает этот домен. Дополнительных действий не требуется."
            }

        # Шаг 3: Выясняем причину блокировки (TCP-порт 443 vs TLS SNI)
        tcp_ok = False
        try:
            with socket.create_connection((ip_addr, 443), timeout=2.5):
                tcp_ok = True
        except Exception:
            tcp_ok = False

        if tcp_ok:
            return {
                "ok": False, "status": "warn", "domain": domain,
                "title": f"Блокировка по SNI / TLS ({ip_addr})",
                "advice": "TCP-соединение проходит, но режется TLS-рукопожатие. Добавьте домен в list-general-user.txt и перезапустите обход."
            }
        else:
            ipset_mode = self.get_ipset_status()
            extra = " (сейчас у вас IPSet отключен — попробуйте включить режим Loaded на главной!)" if ipset_mode == "none" else " (попробуйте другую стратегию или включите IPSet: Loaded)."
            return {
                "ok": False, "status": "err", "domain": domain,
                "title": f"Блокировка по IP-адресу ({ip_addr})",
                "advice": f"Сервер не отвечает даже на уровне TCP-порта 443{extra}"
            }



    def is_winws_running(self):
        for proc in psutil.process_iter(["name"]):
            try:
                if proc.info["name"] and proc.info["name"].lower() == "winws.exe":
                    return True
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        return False

    def is_service_installed(self):
        res = subprocess.run(["sc", "query", "zapret"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        return res.returncode == 0

    def stop_zapret(self):
        subprocess.run(["sc", "stop", "zapret"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        subprocess.run(["taskkill", "/F", "/IM", "winws.exe"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        subprocess.run(["sc", "config", "WinDivert", "start=", "demand"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        subprocess.run(["sc", "config", "WinDivert14", "start=", "demand"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        time.sleep(0.2)

    def _prepare_user_lists(self, lists_dir):
        for fname in ("list-general-user.txt", "list-exclude-user.txt", "ipset-exclude-user.txt"):
            fpath = os.path.join(lists_dir, fname)
            if not os.path.exists(fpath):
                try:
                    with open(fpath, "w", encoding="utf-8"):
                        pass
                except Exception:
                    pass

    def get_game_filter_status(self):
        z_dir = self.config.get("zapret_dir", "")
        for folder in ("utils", "lists"):
            if os.path.exists(os.path.join(z_dir, folder, "game_filter.enabled")):
                return True
        return False

    def set_game_filter(self, enabled):
        z_dir = self.config.get("zapret_dir", "")
        if not z_dir:
            return False
        target_dir = os.path.join(z_dir, "utils") if os.path.exists(os.path.join(z_dir, "utils")) else os.path.join(z_dir, "lists")
        os.makedirs(target_dir, exist_ok=True)
        flag_file = os.path.join(target_dir, "game_filter.enabled")
        if enabled:
            with open(flag_file, "w", encoding="utf-8") as f:
                f.write("ENABLED\n")
        else:
            for folder in ("utils", "lists"):
                p = os.path.join(z_dir, folder, "game_filter.enabled")
                if os.path.exists(p):
                    os.remove(p)
        return True

    def get_ipset_status(self):
        z_dir = self.config.get("zapret_dir", "")
        ipset_file = os.path.join(z_dir, "lists", "ipset-all.txt")
        if not os.path.exists(ipset_file):
            return "none"
        try:
            with open(ipset_file, "r", encoding="utf-8", errors="ignore") as f:
                lines = [l.strip() for l in f if l.strip()]
            if not lines:
                return "none"
            if lines == ["203.0.113.113/32"]:
                return "none"
            return "loaded"
        except Exception:
            return "any"

    def set_ipset_mode(self, mode):
        z_dir = self.config.get("zapret_dir", "")
        lists_dir = os.path.join(z_dir, "lists")
        ipset_file = os.path.join(lists_dir, "ipset-all.txt")
        backup_file = os.path.join(lists_dir, "ipset-all.txt.backup")
        if not os.path.exists(lists_dir):
            return False
        if mode == "none":
            if os.path.exists(ipset_file) and os.path.getsize(ipset_file) > 50:
                with open(ipset_file, "rb") as src, open(backup_file, "wb") as dst:
                    dst.write(src.read())
            with open(ipset_file, "w", encoding="utf-8") as f:
                f.write("203.0.113.113/32\n")
        elif mode == "loaded" and os.path.exists(backup_file):
            with open(backup_file, "rb") as src, open(ipset_file, "wb") as dst:
                dst.write(src.read())
        return True

    def _get_game_filter_ports(self, z_dir):
        if self.get_game_filter_status():
            return "1024-65535", "1024-65535"
        return "12", "12"

    def _parse_winws_args(self, bat_path, z_dir):
        with open(bat_path, "r", encoding="utf-8", errors="ignore") as f:
            raw_lines = f.readlines()

        merged = []
        buf = ""
        for line in raw_lines:
            s = line.strip()
            if not s or s.startswith("::") or s.lower().startswith("rem "):
                continue
            if s.endswith("^"):
                buf += s[:-1].strip() + " "
            else:
                buf += s
                merged.append(buf)
                buf = ""

        bin_dir = os.path.join(z_dir, "bin") + os.sep
        lists_dir = os.path.join(z_dir, "lists") + os.sep
        self._prepare_user_lists(lists_dir)
        gf_tcp, gf_udp = self._get_game_filter_ports(z_dir)

        for line in merged:
            if "winws.exe" in line.lower():
                idx = line.lower().find("winws.exe")
                rest = line[idx + 9:].lstrip('"').strip()
                rest = rest.replace("%BIN%", bin_dir).replace("%LISTS%", lists_dir)
                rest = rest.replace("%GameFilterTCP%", gf_tcp).replace("%GameFilterUDP%", gf_udp)
                rest = rest.replace("%~dp0", z_dir + os.sep)
                args = shlex.split(rest, posix=False)
                return [a.replace('"', '') for a in args if a.replace('"', '')]
        return None
    def start_strategy(self, bat_name, sync_service=False):
        with self._lock:
            self.last_error = ""
            z_dir = self.config.get("zapret_dir", "")
            bat_path = os.path.join(z_dir, bat_name)
            winws_exe = os.path.join(z_dir, "bin", "winws.exe")
            if not os.path.exists(bat_path) or not os.path.exists(winws_exe):
                self.last_error = "Не найден батник или winws.exe"
                return False

            if sync_service and self.is_service_installed():
                ok, _ = self._install_service_unlocked(bat_name)
                if ok:
                    return True

            self.stop_zapret()
            args = self._parse_winws_args(bat_path, z_dir)
            if not args:
                self.last_error = "Не удалось прочитать аргументы из батника"
                return False

            proc = subprocess.Popen(
                [winws_exe] + args,
                cwd=os.path.join(z_dir, "bin"),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW
            )

            for _ in range(15):
                time.sleep(0.1)
                if proc.poll() is not None:
                    out, err = proc.communicate()
                    self.last_error = (err or out or f"Код выхода: {proc.returncode}").strip()
                    return False
                if self.is_winws_running():
                    time.sleep(0.3)
                    return True
            return False

    def install_to_service_manager(self, bat_name):
        with self._lock:
            return self._install_service_unlocked(bat_name)

    def _install_service_unlocked(self, bat_name):
        z_dir = self.config.get("zapret_dir", "")
        bat_path = os.path.join(z_dir, bat_name)
        winws_exe = os.path.join(z_dir, "bin", "winws.exe")
        if not os.path.exists(bat_path) or not os.path.exists(winws_exe):
            return False, "Не найден батник или winws.exe"

        args = self._parse_winws_args(bat_path, z_dir)
        if not args:
            return False, "Не удалось прочитать аргументы стратегии"

        self.stop_zapret()
        subprocess.run(["sc", "delete", "zapret"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        time.sleep(0.4)

        def _quote_arg(a):
            if "=" in a:
                k, v = a.split("=", 1)
                return f'{k}=\\"{v}\\"' if " " in v else a
            return f'\\"{a}\\"' if " " in a else a

        formatted_args = " ".join(_quote_arg(a) for a in args)
        bin_path = f'"{winws_exe}" {formatted_args}'

        res = subprocess.run(
            ["sc", "create", "zapret", "binPath=", bin_path, "DisplayName=", "zapret", "start=", "auto"],
            capture_output=True, encoding="cp866", errors="ignore", creationflags=subprocess.CREATE_NO_WINDOW
        )
        if res.returncode != 0:
            err_msg = (res.stderr or res.stdout or f"Код {res.returncode}").strip()
            return False, f"Ошибка создания службы: {err_msg}"

        subprocess.run(
            ["reg", "add", r"HKLM\System\CurrentControlSet\Services\zapret", "/v", "zapret-discord-youtube", "/t", "REG_SZ", "/d", bat_name, "/f"],
            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW
        )
        subprocess.run(["sc", "description", "zapret", "Zapret DPI bypass software"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        start_res = subprocess.run(["sc", "start", "zapret"], capture_output=True, encoding="cp866", errors="ignore", creationflags=subprocess.CREATE_NO_WINDOW)
        time.sleep(0.6)

        if self.is_winws_running():
            return True, f"Установлено в Service Manager: {bat_name}"
        err_text = (start_res.stderr or start_res.stdout or f"Код {start_res.returncode}").strip()
        return False, f"Служба не запустилась: {err_text}"

    def add_domain_to_list(self, domain):
        z_dir = self.config.get("zapret_dir", "")
        clean_domain = domain.replace("https://", "").replace("http://", "").split("/")[0].strip().lower()
        if not clean_domain:
            return False, "Пустой домен"

        user_list = os.path.join(z_dir, "lists", "list-general-user.txt")
        main_list = os.path.join(z_dir, "lists", "list-general.txt")
        all_existing = set()
        for fpath in (user_list, main_list):
            if os.path.exists(fpath):
                with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                    all_existing.update(line.strip().lower() for line in f if line.strip())

        if clean_domain in all_existing:
            return False, f"Домен {clean_domain} уже есть в списках"

        target_path = user_list if os.path.exists(os.path.dirname(user_list)) else main_list
        if not os.path.exists(os.path.dirname(target_path)):
            return False, "Папка lists не найдена"

        with open(target_path, "a", encoding="utf-8") as f:
            f.write(f"\n{clean_domain}")
        return True, f"Добавлено в {os.path.basename(target_path)}: {clean_domain}"
    
    
    
    def check_flowseal_updates(self):
        import urllib.request
        z_dir = self.config.get("zapret_dir", "")
        local_ver = "неизвестна"
        ver_file = os.path.join(z_dir, "utils", "version.txt")
        if os.path.exists(ver_file):
            with open(ver_file, "r", encoding="utf-8", errors="ignore") as f:
                local_ver = f.read().strip()
        else:
            m = re.search(r'(\d+\.\d+\.\d+)', os.path.basename(z_dir))
            if m:
                local_ver = m.group(1)

        try:
            fallback_url = "https://api.github." + "com/Flowseal/zapret-discord-youtube/releases"
            req = urllib.request.Request(
                "https://api.github.com/repos/Flowseal/zapret-discord-youtube/releases/latest",
                headers={"User-Agent": "ZapretAutoManager"}
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                latest_tag = data.get("tag_name", "").lstrip("v")
                url = data.get("html_url", fallback_url)
                zip_url = ""
                for asset in data.get("assets", []):
                    if asset.get("name", "").lower().endswith(".zip"):
                        zip_url = asset.get("browser_download_url", "")
                        break
                return {"ok": True, "local": local_ver, "latest": latest_tag, "url": url, "zip_url": zip_url}
        except Exception as e:
            return {"ok": False, "error": str(e)}


    def update_flowseal_build(self, zip_url):
        z_dir = self.config.get("zapret_dir", "")
        if not z_dir or not os.path.exists(z_dir) or not zip_url:
            return False, "Не найдена папка Zapret или ссылка на архив"

        # 1. Сохраняем текущие режимы Game Filter и IPSet
        saved_gf = self.get_game_filter_status()
        saved_ipset = self.get_ipset_status()

        # 2. Делаем слепок строк из общих списков до обновления, чтобы не потерять ручные правки
        lists_dir = os.path.join(z_dir, "lists")
        managed_lists = ("list-general.txt", "list-exclude.txt", "ipset-exclude.txt")
        old_lines_map = {}
        for fname in managed_lists:
            fpath = os.path.join(lists_dir, fname)
            if os.path.exists(fpath):
                with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                    old_lines_map[fname] = [l.strip() for l in f if l.strip() and not l.strip().startswith("#")]

        tmp_zip = os.path.join(z_dir, "_update_tmp.zip")
        tmp_extract = os.path.join(z_dir, "_update_tmp_dir")
        try:
            self.stop_zapret()
            req = urllib.request.Request(zip_url, headers={"User-Agent": "ZapretAutoManager"})
            with urllib.request.urlopen(req, timeout=25) as resp, open(tmp_zip, "wb") as out:
                shutil.copyfileobj(resp, out)

            if os.path.exists(tmp_extract):
                shutil.rmtree(tmp_extract, ignore_errors=True)
            with zipfile.ZipFile(tmp_zip, "r") as zf:
                zf.extractall(tmp_extract)

            entries = os.listdir(tmp_extract)
            src_root = os.path.join(tmp_extract, entries[0]) if len(entries) == 1 and os.path.isdir(os.path.join(tmp_extract, entries[0])) else tmp_extract

            # Копируем файлы новой сборки, не трогая *-user.txt и targets.txt
            skip_names = {"list-general-user.txt", "list-exclude-user.txt", "ipset-exclude-user.txt", "targets.txt"}
            for root, dirs, files in os.walk(src_root):
                rel = os.path.relpath(root, src_root)
                dst_dir = z_dir if rel == "." else os.path.join(z_dir, rel)
                os.makedirs(dst_dir, exist_ok=True)
                for fname in files:
                    if fname.lower() in skip_names and os.path.exists(os.path.join(dst_dir, fname)):
                        continue
                    shutil.copy2(os.path.join(root, fname), os.path.join(dst_dir, fname))

            # 3. Возвращаем уникальные кастомные домены в list-general.txt / list-exclude.txt без дубликатов
            restored_count = 0
            for fname, old_items in old_lines_map.items():
                fpath = os.path.join(lists_dir, fname)
                if not os.path.exists(fpath):
                    continue
                with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                    new_items_lower = {l.strip().lower() for l in f if l.strip()}

                custom_diff = []
                seen_diff = set()
                for item in old_items:
                    low = item.lower()
                    if low not in new_items_lower and low not in seen_diff:
                        custom_diff.append(item)
                        seen_diff.add(low)

                if custom_diff:
                    with open(fpath, "a", encoding="utf-8") as f:
                        f.write("\n" + "\n".join(custom_diff) + "\n")
                    restored_count += len(custom_diff)

            # 4. Восстанавливаем состояния Game Filter и IPSet
            self.set_game_filter(saved_gf)
            self.set_ipset_mode(saved_ipset)

            extra = f" | Перенесено строк: {restored_count}" if restored_count else ""
            return True, f"Сборка Flowseal обновлена! Режимы и списки сохранены{extra}"
        except Exception as e:
            return False, f"Ошибка обновления: {e}"
        finally:
            for p in (tmp_zip, tmp_extract):
                try:
                    if os.path.isfile(p):
                        os.remove(p)
                    elif os.path.isdir(p):
                        shutil.rmtree(p, ignore_errors=True)
                except Exception:
                    pass




    def detect_conflicts(self):
        conflict_map = {
            "goodbyedpi.exe": "GoodbyeDPI",
            "amneziawg.exe": "AmneziaWG VPN",
            "v2rayn.exe": "v2rayN",
            "nekobox.exe": "NekoBox",
            "nekoray.exe": "NekoRay",
            "hiddify.exe": "Hiddify",
            "sing-box.exe": "sing-box",
            "wireguard.exe": "WireGuard VPN",
            "openvpn.exe": "OpenVPN"
        }
        found = []
        winws_count = 0
        for proc in psutil.process_iter(["name"]):
            try:
                pname = (proc.info["name"] or "").lower()
                if pname == "winws.exe":
                    winws_count += 1
                elif pname in conflict_map and conflict_map[pname] not in found:
                    found.append(conflict_map[pname])
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        if winws_count > 1:
            found.append(f"Дубль winws.exe ({winws_count} шт.)")
        return found

    def force_cleanup_services(self):
        with self._lock:
            self.stop_zapret()
            for svc in ("zapret", "WinDivert", "WinDivert14", "GoodbyeDPI"):
                subprocess.run(["sc", "stop", svc], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
                subprocess.run(["sc", "delete", svc], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            time.sleep(0.4)
            return True, "Службы zapret и драйверы WinDivert принудительно очищены."

    def get_strategy_tags(self, bat_name):
        z_dir = self.config.get("zapret_dir", "")
        bat_path = os.path.join(z_dir, bat_name)
        if not os.path.exists(bat_path):
            return []
        try:
            with open(bat_path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read().lower()
            tags = []
            if "fake" in content:
                tags.append("FAKE")
            if "multisplit" in content or "multidisorder" in content:
                tags.append("MULTI")
            elif "split2" in content or "split" in content:
                tags.append("SPLIT")
            if "disorder" in content:
                tags.append("DISORDER")
            if "quic" in content or "--filter-udp=443" in content:
                tags.append("QUIC")
            if "badseq" in content or "badsum" in content:
                tags.append("BADSEQ")
            return tags[:4]
        except Exception:
            return []



class NetworkTester:
    @staticmethod
    def load_targets_from_zapret(z_dir, fallback_urls):
        targets_file = os.path.join(z_dir, "utils", "targets.txt")
        if not os.path.exists(targets_file):
            return fallback_urls
        parsed = []
        with open(targets_file, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                s = line.strip()
                if not s or s.startswith("#") or s.startswith("//"):
                    continue
                if "=" in s:
                    name, url = s.split("=", 1)
                    name, url = name.strip().strip('"'), url.strip().strip('"')
                    if url.startswith("http"):
                        parsed.append({"name": name, "url": url})
        return parsed if parsed else fallback_urls
    
    
    
    @staticmethod
    def check_base_internet():
        # 1. Быстрая проверка сокетом до 77.88.8.8:53 (не зависит от DNS и HTTP)
        try:
            import socket
            with socket.create_connection(("77.88.8.8", 53), timeout=1.5):
                return True
        except Exception:
            pass

        # 2. Резервная проверка по HTTPS до нейтральных ресурсов
        for test_url in ("https://ya.ru", "https://vk.com"):
            ok, _ = NetworkTester.check_url_curl(test_url)
            if ok:
                return True
        return False


    @staticmethod
    def check_url_curl(url):
        try:
            proc = subprocess.run(
                [
                    "curl.exe", "-I", "-s", "-A", "Mozilla/5.0",
                    "-o", "NUL", "-w", "%{http_code}:%{time_connect}",
                    "--connect-timeout", "2", "--max-time", "3", url
                ],
                capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW
            )
            out = proc.stdout.strip()
            if ":" in out:
                code, t_sec = out.split(":", 1)
                if code.isdigit() and int(code) > 0:
                    return True, round(float(t_sec.replace(",", ".")) * 1000)
            return False, 9999
        except Exception:
            return False, 9999

    def run_tests(self, urls, check_base_net=True):
        if check_base_net and not self.check_base_internet():
            return {"internet_ok": False, "results": [], "passed": 0, "total": len(urls), "avg_ping": 9999}


        def _worker(item):
            ok, ping = self.check_url_curl(item["url"])
            return {"name": item["name"], "ok": ok, "ping": ping}

        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(_worker, urls))

        passed = sum(1 for r in results if r["ok"])
        pings = [r["ping"] for r in results if r["ok"]]
        avg_ping = round(sum(pings) / len(pings)) if pings else 9999
        return {"internet_ok": True, "results": results, "passed": passed, "total": len(urls), "avg_ping": avg_ping}

class TrafficSniffer:
    def __init__(self, controller, get_current_strategy_cb, log_cb, is_testing_cb=None):
        self.controller = controller
        self.get_current_strategy_cb = get_current_strategy_cb
        self.log_cb = log_cb
        self.is_testing_cb = is_testing_cb or (lambda: False)
        self.running = False
        self._seen_domains = set()
        self._fail_counts = {}
        self._ignore_suffixes = (
            "yandex.ru", "ya.ru", "vk.com", "mail.ru", "gosuslugi.ru",
            "googleapis.com", "gstatic.com", "microsoft.com", "windowsupdate.com",
            "google.com", "youtube.com", "ytimg.com", "googlevideo.com", "youtu.be",
            "discord.com", "discordapp.com", "discord.gg", "cloudflare.com",
            "local", "localhost"
        )

    @staticmethod
    def _extract_sni(payload):
        try:
            if len(payload) < 43 or payload[0] != 0x16 or payload[5] != 0x01:
                return None
            pos = 43 + payload[43] + 1
            cipher_len = int.from_bytes(payload[pos:pos+2], "big")
            pos += 2 + cipher_len
            pos += 1 + payload[pos]
            ext_total = int.from_bytes(payload[pos:pos+2], "big")
            pos += 2
            end = pos + ext_total
            while pos + 4 <= end and pos + 4 <= len(payload):
                ext_type = int.from_bytes(payload[pos:pos+2], "big")
                ext_len = int.from_bytes(payload[pos+2:pos+4], "big")
                pos += 4
                if ext_type == 0x0000:
                    name_len = int.from_bytes(payload[pos+3:pos+5], "big")
                    return payload[pos+5:pos+5+name_len].decode("ascii", errors="ignore").lower()
                pos += ext_len
        except Exception:
            pass
        return None

    def start(self):
        if self.running:
            return
        self.running = True
        threading.Thread(target=self._sniff_loop, daemon=True).start()

    def _register_fail(self, sni):
        if self.is_testing_cb() or sni in self._seen_domains or sni.endswith(self._ignore_suffixes):
            return
        now = time.time()
        count, first_ts = self._fail_counts.get(sni, (0, now))
        if now - first_ts > 12:
            count, first_ts = 1, now
        else:
            count += 1
        self._fail_counts[sni] = (count, first_ts)
        if count >= 3:
            self._seen_domains.add(sni)
            del self._fail_counts[sni]
            threading.Thread(target=self._verify_and_unblock, args=(sni,), daemon=True).start()

    def _verify_and_unblock(self, domain):
        if self.is_testing_cb():
            return
        parts = domain.split(".")
        target = ".".join(parts[-2:]) if len(parts) > 2 and parts[-2] not in ("co", "com", "org", "net") else domain
        ok_net, _ = NetworkTester.check_url_curl(f"https://{target}")
        if ok_net:
            return
        ok, msg = self.controller.add_domain_to_list(target)
        if ok:
            self.log_cb(f"[Авто-перехват] Подтверждена блокировка → {msg}", "ok")
            curr = self.get_current_strategy_cb()
            if curr:
                self.controller.start_strategy(curr, sync_service=True)

    def _sniff_loop(self):
        try:
            import pydivert
        except ImportError:
            return
        flt = "tcp.DstPort == 443 or (tcp.SrcPort == 443 and tcp.Rst)"
        pending = {}
        try:
            with pydivert.WinDivert(flt, flags=pydivert.Flag.SNIFF) as w:
                for pkt in w:
                    if not self.running:
                        break
                    now = time.time()
                    if len(pending) > 200:
                        pending = {k: v for k, v in pending.items() if now - v[1] < 6}
                    if pkt.is_outbound and pkt.payload:
                        sni = self._extract_sni(bytes(pkt.payload))
                        if sni and not sni.endswith(self._ignore_suffixes):
                            key = (pkt.dst_addr, pkt.src_port)
                            if key in pending:
                                self._register_fail(sni)
                                del pending[key]
                            else:
                                pending[key] = (sni, now)
                    elif pkt.is_inbound and pkt.tcp.rst:
                        key = (pkt.src_addr, pkt.dst_port)
                        if key in pending:
                            sni, _ = pending.pop(key)
                            self._register_fail(sni)
        except Exception as e:
            self.log_cb(f"Ошибка сниффера: {e}", "err")
