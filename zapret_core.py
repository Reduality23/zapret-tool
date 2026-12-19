import os
import re
import time
import glob
import shlex
import subprocess
from concurrent.futures import ThreadPoolExecutor
import psutil
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs



class ZapretController:
    def __init__(self, config):
        self.config = config
        self.last_error = ""

    def get_strategies(self):
        z_dir = self.config.get("zapret_dir", "")
        if not z_dir or not os.path.exists(z_dir):
            return []
        pattern = os.path.join(z_dir, "general*.bat")
        files = [os.path.basename(f) for f in glob.glob(pattern) if not os.path.basename(f).startswith("_tmp_")]
        files.sort(key=lambda s: [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', s)])
        return files

    def is_winws_running(self):
        for proc in psutil.process_iter(["name"]):
            try:
                if proc.info["name"] and proc.info["name"].lower() == "winws.exe":
                    return True
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        return False

    def stop_zapret(self):
        subprocess.run(["sc", "stop", "zapret"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        subprocess.run(["taskkill", "/F", "/IM", "winws.exe"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        # Гарантируем, что Windows не перевела драйвер WinDivert в состояние disabled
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

    def _get_game_filter_ports(self, z_dir):
        for folder in ("utils", "lists"):
            flag_file = os.path.join(z_dir, folder, "game_filter.enabled")
            if os.path.exists(flag_file):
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

                rest = rest.replace("%BIN%", bin_dir)
                rest = rest.replace("%LISTS%", lists_dir)
                rest = rest.replace("%GameFilterTCP%", gf_tcp)
                rest = rest.replace("%GameFilterUDP%", gf_udp)
                rest = rest.replace("%~dp0", z_dir + os.sep)

                args = shlex.split(rest, posix=False)
                clean_args = [a.replace('"', '') for a in args if a.replace('"', '')]
                return clean_args
        return None

    def start_strategy(self, bat_name):
        self.last_error = ""
        self._lock = threading.Lock()
        z_dir = self.config.get("zapret_dir", "")
        bat_path = os.path.join(z_dir, bat_name)
        winws_exe = os.path.join(z_dir, "bin", "winws.exe")
        if not os.path.exists(bat_path) or not os.path.exists(winws_exe):
            self.last_error = "Не найден батник или winws.exe"
            return False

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

    def add_domain_to_list(self, domain):
        z_dir = self.config.get("zapret_dir", "")
        clean_domain = domain.replace("https://", "").replace("http://", "").split("/")[0].strip()
        if not clean_domain:
            return False, "Пустой домен"

        user_list = os.path.join(z_dir, "lists", "list-general-user.txt")
        main_list = os.path.join(z_dir, "lists", "list-general.txt")
        list_path = user_list if os.path.exists(user_list) else main_list

        if not os.path.exists(list_path):
            return False, f"Файл не найден: {list_path}"

        with open(list_path, "r", encoding="utf-8") as f:
            lines = [line.strip() for line in f.readlines()]

        if clean_domain in lines:
            return False, "Домен уже есть в списке"

        with open(list_path, "a", encoding="utf-8") as f:
            f.write(f"\n{clean_domain}")

        return True, f"Добавлено в {os.path.basename(list_path)}: {clean_domain}"
    
    def install_to_service_manager(self, bat_name):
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
        time.sleep(0.5)

        # Правильное экранирование путей с пробелами для службы Windows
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
                    name = name.strip().strip('"')
                    url = url.strip().strip('"')
                    if url.startswith("http"):
                        parsed.append({"name": name, "url": url})
        return parsed if parsed else fallback_urls

    @staticmethod
    def check_url_curl(url):
        try:
            proc = subprocess.run(
                [
                    "curl.exe", "-I", "-s", "-A", "Mozilla/5.0",
                    "-o", "NUL", "-w", "%{http_code}:%{time_connect}",
                    "--connect-timeout", "2", "--max-time", "3", url
                ],
                capture_output=True,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            out = proc.stdout.strip()
            if ":" in out:
                code, t_sec = out.split(":", 1)
                if code.isdigit() and int(code) > 0:
                    ping_ms = round(float(t_sec.replace(",", ".")) * 1000)
                    return True, ping_ms
            return False, 9999
        except Exception:
            return False, 9999


    def run_tests(self, urls):
        net_ok, _ = self.check_url_curl("https://ya.ru")
        if not net_ok:
            return {"internet_ok": False, "results": [], "passed": 0, "total": len(urls), "avg_ping": 9999}

        def _worker(item):
            ok, ping = self.check_url_curl(item["url"])
            return {"name": item["name"], "ok": ok, "ping": ping}

        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(_worker, urls))

        passed = sum(1 for r in results if r["ok"])
        pings = [r["ping"] for r in results if r["ok"]]
        avg_ping = round(sum(pings) / len(pings)) if pings else 9999

        return {
            "internet_ok": True,
            "results": results,
            "passed": passed,
            "total": len(urls),
            "avg_ping": avg_ping
        }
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
            pos = 43
            sess_len = payload[pos]
            pos += 1 + sess_len
            cipher_len = int.from_bytes(payload[pos:pos+2], "big")
            pos += 2 + cipher_len
            comp_len = payload[pos]
            pos += 1 + comp_len
            ext_total_len = int.from_bytes(payload[pos:pos+2], "big")
            pos += 2
            end = pos + ext_total_len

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
        if self.is_testing_cb():
            return
        
        if sni in self._seen_domains or sni.endswith(self._ignore_suffixes):
            return

        now = time.time()
        count, first_ts = self._fail_counts.get(sni, (0, now))
        # Если прошло больше 12 секунд с первой ошибки — сбрасываем счётчик
        if now - first_ts > 12:
            count = 1
            first_ts = now
        else:
            count += 1

        self._fail_counts[sni] = (count, first_ts)

        # Срабатываем только после 3 подтверждённых сбоев подряд
        if count >= 3:
            self._seen_domains.add(sni)
            del self._fail_counts[sni]
            threading.Thread(target=self._verify_and_unblock, args=(sni,), daemon=True).start()

    def _verify_and_unblock(self, domain):
        if self.is_testing_cb():
            return
        
        parts = domain.split(".")
        target_domain = ".".join(parts[-2:]) if len(parts) > 2 and parts[-2] not in ("co", "com", "org", "net") else domain

        # Контрольная проверка через curl: если сайт и так доступен, не трогаем списки
        is_accessible, _ = NetworkTester.check_url_curl(f"https://{target_domain}")
        if is_accessible:
            return

        ok, msg = self.controller.add_domain_to_list(target_domain)
        if ok:
            self.log_cb(f"[Авто-перехват] Подтверждена блокировка → {msg}", "ok")
            curr = self.get_current_strategy_cb()
            if curr:
                self.log_cb(f"[Авто-перехват] Перезапуск {curr}...", "info")
                self.controller.start_strategy(curr)

    def _sniff_loop(self):
        try:
            import pydivert
        except ImportError:
            self.log_cb("Модуль pydivert не установлен — авто-перехват доменов отключён.", "err")
            return

        flt = "tcp.DstPort == 443 or (tcp.SrcPort == 443 and tcp.Rst)"
        pending_connections = {}

        try:
            with pydivert.WinDivert(flt, flags=pydivert.Flag.SNIFF) as w:
                for packet in w:
                    if not self.running:
                        break

                    now = time.time()
                    if len(pending_connections) > 200:
                        pending_connections = {k: v for k, v in pending_connections.items() if now - v[1] < 6}

                    if packet.is_outbound and packet.payload:
                        sni = self._extract_sni(bytes(packet.payload))
                        if sni and not sni.endswith(self._ignore_suffixes):
                            key = (packet.dst_addr, packet.src_port)
                            if key in pending_connections:
                                self._register_fail(sni)
                                del pending_connections[key]
                            else:
                                pending_connections[key] = (sni, now)

                    elif packet.is_inbound and packet.tcp.rst:
                        key = (packet.src_addr, packet.dst_port)
                        if key in pending_connections:
                            sni, _ = pending_connections.pop(key)
                            self._register_fail(sni)

        except Exception as e:
            self.log_cb(f"Ошибка сетевого сниффера: {e}", "err")


