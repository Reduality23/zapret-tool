import customtkinter as ctk

BG_WINDOW = ("#f3f4f6", "#09090b")
BG_CARD = ("#ffffff", "#121216")
BG_INPUT = ("#f9fafb", "#0d0d10")
BORDER_CARD = ("#e5e7eb", "#222228")
ACCENT_BLUE = ("#2563eb", "#3b82f6")
ACCENT_HOVER = ("#1d4ed8", "#2563eb")
BTN_SEC = ("#e5e7eb", "#1e1e24")
BTN_SEC_HOVER = ("#d1d5db", "#2a2a32")
TEXT_SEC = ("#111827", "#f3f4f6")

def build_main_interface(app):
    app.configure(fg_color=BG_WINDOW)
    app.grid_columnconfigure(0, weight=1)
    app.grid_rowconfigure(4, weight=1)

    # 1. Шапка: заголовок, статус winws.exe, автозапуск и тема
    header = ctk.CTkFrame(app, fg_color="transparent")
    header.grid(row=0, column=0, padx=18, pady=(14, 6), sticky="ew")
    header.grid_columnconfigure(1, weight=1)

    ctk.CTkLabel(
        header, text="Zapret Auto-Manager",
        font=ctk.CTkFont(size=20, weight="bold")
    ).grid(row=0, column=0, sticky="w")

    app.status_badge = ctk.CTkLabel(
        header, text="● Проверка...",
        font=ctk.CTkFont(size=12, weight="bold"), text_color="#888888"
    )
    app.status_badge.grid(row=0, column=1, padx=14, sticky="w")

    app.autostart_btn = ctk.CTkButton(
        header, text="Автозапуск: ВЫКЛ", width=130, height=28,
        font=ctk.CTkFont(size=11, weight="bold"), corner_radius=8,
        fg_color=BTN_SEC, hover_color=BTN_SEC_HOVER, text_color=TEXT_SEC,
        command=app.toggle_autostart_action
    )
    app.autostart_btn.grid(row=0, column=2, padx=(0, 12))

    app.theme_switch = ctk.CTkSwitch(
        header, text="Тёмная тема", font=ctk.CTkFont(size=12),
        progress_color=ACCENT_BLUE, command=app.toggle_theme
    )
    if app.config.get("theme") == "dark":
        app.theme_switch.select()
    app.theme_switch.grid(row=0, column=3, sticky="e")

    # 2. Карточка папки и выбора стратегии
    card_strat = ctk.CTkFrame(app, corner_radius=12, fg_color=BG_CARD, border_width=1, border_color=BORDER_CARD)
    card_strat.grid(row=1, column=0, padx=18, pady=6, sticky="ew")
    card_strat.grid_columnconfigure(1, weight=1)

    ctk.CTkButton(
        card_strat, text="Папка Zapret", width=120, height=32,
        corner_radius=8, fg_color=BTN_SEC, hover_color=BTN_SEC_HOVER,
        text_color=TEXT_SEC, command=app.select_zapret_folder
    ).grid(row=0, column=0, padx=12, pady=(12, 6), sticky="w")

    app.dir_label = ctk.CTkLabel(
        card_strat, text=app.config.get("zapret_dir") or "Папка не выбрана",
        anchor="w", text_color=("#555555", "#9ca3af")
    )
    app.dir_label.grid(row=0, column=1, columnspan=2, padx=8, pady=(12, 6), sticky="ew")

    ctk.CTkLabel(
        card_strat, text="Активная стратегия:", font=ctk.CTkFont(weight="bold")
    ).grid(row=1, column=0, padx=12, pady=6, sticky="w")

    app.strategy_var = ctk.StringVar(value=app.config.get("current_strategy", ""))
    app.strategy_menu = ctk.CTkOptionMenu(
        card_strat, variable=app.strategy_var, values=["Нет стратегий"],
        height=32, corner_radius=8,
        fg_color=("#e5e7eb", "#1a1a20"), button_color=("#d1d5db", "#25252d"),
        button_hover_color=("#9ca3af", "#32323c"), text_color=TEXT_SEC,
        command=app.on_manual_strategy_select
    )
    app.strategy_menu.grid(row=1, column=1, padx=(8, 6), pady=6, sticky="ew")

    app.service_btn = ctk.CTkButton(
        card_strat, text="В службу", width=95, height=32, corner_radius=8,
        fg_color=BTN_SEC, hover_color=BTN_SEC_HOVER,
        text_color=TEXT_SEC, command=app.install_service_action
    )
    app.service_btn.grid(row=1, column=2, padx=(0, 12), pady=6)

    app.auto_apply_var = ctk.BooleanVar(value=app.config.get("auto_apply", True))
    ctk.CTkCheckBox(
        card_strat, text="Автоматически применять лучшую стратегию при сбое (и обновлять службу)",
        variable=app.auto_apply_var, font=ctk.CTkFont(size=12),
        fg_color=ACCENT_BLUE, hover_color=ACCENT_HOVER, border_color=BORDER_CARD,
        command=app.save_auto_apply
    ).grid(row=2, column=0, columnspan=3, padx=12, pady=(4, 12), sticky="w")

    # 3. Карточка кнопок проверки и прогресс-бара
    action_frame = ctk.CTkFrame(app, corner_radius=12, fg_color=BG_CARD, border_width=1, border_color=BORDER_CARD)
    action_frame.grid(row=2, column=0, padx=18, pady=6, sticky="ew")
    action_frame.grid_columnconfigure((0, 1), weight=1)

    app.check_btn = ctk.CTkButton(
        action_frame, text="Проверить текущую", height=36, corner_radius=8,
        fg_color=BTN_SEC, hover_color=BTN_SEC_HOVER, text_color=TEXT_SEC,
        command=lambda: app.start_background_check(force_full=False)
    )
    app.check_btn.grid(row=0, column=0, padx=(12, 6), pady=(12, 8), sticky="ew")

    app.full_test_btn = ctk.CTkButton(
        action_frame, text="Подобрать лучшую (Тест всех)", height=36, corner_radius=8,
        fg_color=ACCENT_BLUE, hover_color=ACCENT_HOVER,
        command=lambda: app.start_background_check(force_full=True)
    )
    app.full_test_btn.grid(row=0, column=1, padx=(6, 6), pady=(12, 8), sticky="ew")

    app.stop_btn = ctk.CTkButton(
        action_frame, text="Стоп", width=75, height=36, corner_radius=8,
        fg_color=("#dc2626", "#7f1d1d"), hover_color=("#b91c1c", "#991b1b"), state="disabled",
        command=app.request_stop_test
    )
    app.stop_btn.grid(row=0, column=2, padx=(0, 12), pady=(12, 8))

    app.progress_bar = ctk.CTkProgressBar(
        action_frame, height=6, corner_radius=3,
        fg_color=("#e5e7eb", "#1a1a20"), progress_color=ACCENT_BLUE
    )
    app.progress_bar.grid(row=1, column=0, columnspan=3, padx=12, pady=(0, 12), sticky="ew")
    app.progress_bar.set(0)

    # 4. Карточка добавления домена
    domain_frame = ctk.CTkFrame(app, corner_radius=12, fg_color=BG_CARD, border_width=1, border_color=BORDER_CARD)
    domain_frame.grid(row=3, column=0, padx=18, pady=6, sticky="ew")
    domain_frame.grid_columnconfigure(0, weight=1)

    app.domain_entry = ctk.CTkEntry(
        domain_frame, height=34, corner_radius=8,
        fg_color=BG_INPUT, border_color=BORDER_CARD,
        placeholder_text="Добавить сайт в обход (например: rutracker.org)"
    )
    app.domain_entry.grid(row=0, column=0, padx=(12, 8), pady=10, sticky="ew")

    ctk.CTkButton(
        domain_frame, text="Добавить + Рестарт", width=155, height=34,
        corner_radius=8, fg_color=BTN_SEC, hover_color=BTN_SEC_HOVER,
        text_color=TEXT_SEC, command=app.add_domain_action
    ).grid(row=0, column=1, padx=(0, 12), pady=10)

    # 5. Журнал событий
    log_container = ctk.CTkFrame(app, corner_radius=12, fg_color=BG_CARD, border_width=1, border_color=BORDER_CARD)
    log_container.grid(row=4, column=0, padx=18, pady=(6, 16), sticky="nsew")
    log_container.grid_columnconfigure(0, weight=1)
    log_container.grid_rowconfigure(1, weight=1)

    log_header = ctk.CTkFrame(log_container, fg_color="transparent")
    log_header.grid(row=0, column=0, padx=12, pady=(8, 2), sticky="ew")
    log_header.grid_columnconfigure(0, weight=1)

    ctk.CTkLabel(
        log_header, text="Журнал диагностики",
        font=ctk.CTkFont(size=12, weight="bold"), text_color=("#555555", "#9ca3af")
    ).grid(row=0, column=0, sticky="w")

    ctk.CTkButton(
        log_header, text="Очистить", width=70, height=22,
        font=ctk.CTkFont(size=11), fg_color="transparent",
        border_width=1, border_color=BORDER_CARD, text_color=("#333333", "#9ca3af"),
        command=app.clear_log
    ).grid(row=0, column=1, sticky="e")

    app.log_box = ctk.CTkTextbox(
        log_container, font=ctk.CTkFont(family="Consolas", size=12),
        fg_color=BG_INPUT, corner_radius=8, wrap="word"
    )
    app.log_box.grid(row=1, column=0, padx=10, pady=(2, 10), sticky="nsew")

    app.log_box.tag_config("ok", foreground="#4ade80")
    app.log_box.tag_config("err", foreground="#f87171")
    app.log_box.tag_config("info", foreground="#60a5fa")
    app.log_box.tag_config("time", foreground="#6b7280")

def open_report_window(app, best_strat, best_res, results_table):
    win = ctk.CTkToplevel(app)
    win.configure(fg_color=BG_WINDOW)
    win.title("Отчёт диагностики Zapret")
    win.geometry("540x430")
    win.attributes("-topmost", True)
    win.lift()
    win.focus_force()

    ctk.CTkLabel(
        win, text=f"Лучшая стратегия: {best_strat}",
        font=ctk.CTkFont(size=16, weight="bold")
    ).pack(pady=(16, 4), padx=15)

    ctk.CTkLabel(
        win,
        text=f"Работоспособность: {best_res['passed']}/{best_res['total']}  •  Средний пинг: {best_res['avg_ping']} мс",
        text_color="#4ade80" if best_res["passed"] == best_res["total"] else "#facc15"
    ).pack(pady=(0, 10))

    # Прокручиваемый список карточек со стратегиями и кнопкой «Подробнее»
    scroll = ctk.CTkScrollableFrame(
        win, fg_color=BG_INPUT, border_width=1, border_color=BORDER_CARD, corner_radius=8
    )
    scroll.pack(fill="both", expand=True, padx=16, pady=5)
    scroll.grid_columnconfigure(0, weight=1)

    def show_details(strat_name, res_data):
        det = ctk.CTkToplevel(win)
        det.configure(fg_color=BG_WINDOW)
        det.title(f"Детали: {strat_name}")
        det.geometry("420x380")
        det.transient(win)
        det.grab_set()
        det.attributes("-topmost", True)
        det.after(10, lambda: (det.lift(), det.focus_force()))


        ctk.CTkLabel(
            det, text=strat_name,
            font=ctk.CTkFont(size=15, weight="bold")
        ).pack(pady=(14, 2), padx=15)

        ctk.CTkLabel(
            det,
            text=f"Итог: {res_data['passed']}/{res_data['total']}  •  Пинг: {res_data['avg_ping']} мс",
            text_color="#4ade80" if res_data["passed"] == res_data["total"] else "#facc15"
        ).pack(pady=(0, 8))

        det_box = ctk.CTkTextbox(
            det, font=ctk.CTkFont(family="Consolas", size=12),
            fg_color=BG_INPUT, border_width=1, border_color=BORDER_CARD, corner_radius=8
        )
        det_box.pack(fill="both", expand=True, padx=14, pady=4)
        det_box.tag_config("ok", foreground="#4ade80")
        det_box.tag_config("err", foreground="#f87171")

        items = res_data.get("results", [])
        if not items:
            det_box.insert("end", "Движок winws.exe не запустился для этой стратегии.\n", "err")
        else:
            # Сначала выводим неработающие сервисы, чтобы сразу бросались в глаза
            sorted_items = sorted(items, key=lambda x: x["ok"])
            for item in sorted_items:
                if item["ok"]:
                    det_box.insert("end", f"[ OK ]  {item['name']:<24} {item['ping']} мс\n", "ok")
                else:
                    det_box.insert("end", f"[FAIL]  {item['name']:<24} не отвечает\n", "err")

        det_box.configure(state="disabled")

        ctk.CTkButton(
            det, text="Закрыть", width=110,
            fg_color=BTN_SEC, hover_color=BTN_SEC_HOVER,
            text_color=TEXT_SEC, command=det.destroy
        ).pack(pady=12)

    for row_idx, (strat, r) in enumerate(results_table):
        row = ctk.CTkFrame(scroll, fg_color=BG_CARD, corner_radius=6, border_width=1, border_color=BORDER_CARD)
        row.grid(row=row_idx, column=0, padx=4, pady=3, sticky="ew")
        row.grid_columnconfigure(0, weight=1)

        is_full = r["passed"] == r["total"]
        status_str = f"{r['passed']}/{r['total']}"
        status_color = "#4ade80" if is_full else ("#facc15" if r["passed"] > 0 else "#f87171")

        ctk.CTkLabel(
            row, text=strat, anchor="w",
            font=ctk.CTkFont(family="Consolas", size=12)
        ).grid(row=0, column=0, padx=10, pady=6, sticky="ew")

        ctk.CTkLabel(
            row, text=f"[{status_str}] {r['avg_ping']} мс",
            font=ctk.CTkFont(family="Consolas", size=12, weight="bold"),
            text_color=status_color
        ).grid(row=0, column=1, padx=8, pady=6)

        ctk.CTkButton(
            row, text="Подробнее", width=85, height=24,
            font=ctk.CTkFont(size=11), corner_radius=6,
            fg_color=BTN_SEC, hover_color=BTN_SEC_HOVER, text_color=TEXT_SEC,
            command=lambda s=strat, res=r: show_details(s, res)
        ).grid(row=0, column=2, padx=(4, 8), pady=6)

    btn_row = ctk.CTkFrame(win, fg_color="transparent")
    btn_row.pack(pady=12)

    def apply_and_close():
        app.on_manual_strategy_select(best_strat)
        win.destroy()

    if not app.config.get("auto_apply", True):
        ctk.CTkButton(btn_row, text="Применить лучшую", fg_color=ACCENT_BLUE, command=apply_and_close).pack(side="left", padx=6)

    ctk.CTkButton(
        btn_row, text="Закрыть",
        fg_color=BTN_SEC, hover_color=BTN_SEC_HOVER,
        text_color=TEXT_SEC, command=win.destroy
    ).pack(side="left", padx=6)

