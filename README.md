# Zapret Auto-Manager

Современный менеджер сборок **Zapret (Flowseal)** для Windows с автоматическим подбором стратегий, перехватом заблокированных доменов и интеграцией в службы.

## Возможности
- **Умный подбор и живой пинг:** тестирует батники по целям из targets.txt и показывает пинг прямо в списке.
- **Детализация:** кнопка «Подробнее» напротив каждой стратегии показывает рабочие и недоступные сервисы.
- **Авто-перехват (WinDivert):** отслеживает сбои TLS и сам добавляет домены в list-general-user.txt.
- **Управление сборкой:** переключатели Game Filter и IPSet, установка в службу Windows и автозапуск без UAC.
- **Темы оформления:** Discord Onyx (AMOLED), Dark, Light и Системная.

## Запуск и сборка
1. Скачайте **ZapretAutoManager.exe** из раздела Releases и укажите папку сборки Flowseal.
2. Сборка из исходников: pyinstaller --noconsole --onefile --uac-admin --icon="icon.ico" --add-data "web;web" --add-data "icon.ico;." --name "ZapretAutoManager" zapret_manager.py
