# Перенос AI Laptop Hunter на чистый Windows-компьютер

Этот документ рассчитан на новый ноутбук без Git, Python, GitHub Desktop, PySide6 и других инструментов. Исходный код и личные данные восстанавливаются отдельно.

## Что где хранится

- Исходный код, миграции, тесты, документация и обезличенные seed-примеры: GitHub-репозиторий `Yessenamanov/codex-software-architect-senior-python-developer`.
- Актуальное состояние: `docs/CURRENT_STATE.md`.
- Исходное историческое ТЗ: `docs/SRS.md`; оно сохранено как baseline и не является
  источником истины для уже заменённых Playwright/collector/rating решений.
- Актуальный план deal-intelligence: `docs/DEAL_RANKING_ALGORITHM_V1_DRAFT.md` и
  `docs/HUNTER_KNOWLEDGE_V1_EXPANDED_DRAFT.md`.
- Личная история сделок и настройки: приватная SQLite-копия из переносного архива. Ее нельзя загружать в публичный GitHub.
- Установщик: переносной приватный архив либо новый build из исходников.

## Перед продажей старого ноутбука

1. Закройте AI Laptop Hunter полностью, включая значок в системном трее.
2. Скопируйте созданный архив `AI-Laptop-Hunter-Handoff-PRIVATE-YYYYMMDD.zip` на внешний носитель или в личное закрытое облако.
3. Проверьте на другом устройстве, что ZIP открывается и содержит SQLite backup, Git bundle, установщик, контрольные суммы и `READ_ME_FIRST.txt`.
4. Не удаляйте данные со старого ноутбука, пока эта проверка не выполнена.

GitHub страхует исходники, но не заменяет приватную копию пользовательской базы.

## Вариант 1: только пользоваться программой

1. Перенесите приватный архив на новый ноутбук и проверьте его SHA-256 по `SHA256SUMS.txt`.
2. Запустите `ai-laptop-hunter-setup-0.1.0-windows-x64.exe`.
3. Один раз запустите приложение, затем полностью выйдите из него через значок в трее.
4. Откройте в приложении вкладку **«Резервные копии»**, нажмите **«Восстановить из файла»** и выберите перенесённый файл `*.sqlite3` прямо из архива, флешки или любой папки.
5. Подтвердите восстановление. Приложение проверит файл и автоматически создаст страховочную копию текущего состояния.
6. Откройте **«Диагностика»** и проверьте базу, миграции и последнюю резервную копию.
7. На **«Сбор OLX»** откройте точную папку упакованного расширения, загрузите/проверьте её в
   `chrome://extensions` и после любого обновления программы нажмите **Reload** для расширения,
   чтобы Chrome не продолжал старый service worker.

Не подменяйте рабочий файл базы вручную при запущенном приложении.

## Вариант 2: продолжить разработку

Откройте PowerShell. На обычной Windows 10/11 сначала установите инструменты:

```powershell
winget install --id Git.Git -e
winget install --id Python.Python.3.12 -e
winget install --id GitHub.GitHubDesktop -e
```

Перезапустите PowerShell, чтобы обновился `PATH`. Inno Setup нужен только для сборки установщика:

```powershell
winget install --id JRSoftware.InnoSetup -e
```

Клонируйте репозиторий через GitHub Desktop либо командой:

```powershell
git clone https://github.com/Yessenamanov/codex-software-architect-senior-python-developer.git
cd codex-software-architect-senior-python-developer
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\bootstrap_development.ps1 -WithPackaging
```

Скрипт создает локальную `.venv`, ставит только зависимости проекта и запускает проверки. OCR намеренно не устанавливается автоматически в development bootstrap; установочный пакет содержит Chrome extension. Для сбора достаточно загрузить/перезагрузить расширение и выполнить сопряжение с приложением. Ответ или номер разрешения OLX не требуется.

Запуск из исходников:

```powershell
.\.venv\Scripts\python.exe -m ai_laptop_hunter.presentation.main
```

Проверка состояния:

```powershell
git status
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe scripts\check_utf8.py
```

## Если GitHub недоступен

Файл `ai-laptop-hunter-source-YYYYMMDD.bundle` из приватного архива является автономной копией Git-истории:

```powershell
git clone .\ai-laptop-hunter-source-YYYYMMDD.bundle ai-laptop-hunter
cd ai-laptop-hunter
```

После восстановления добавьте GitHub как `origin`, только если remote отсутствует. Не используйте force-push.

## Что сообщить новому Codex

Откройте клонированную папку как workspace и напишите: «Продолжай AI Laptop Hunter. Сначала полностью прочитай `AGENTS.md` и перечисленные там документы. Компьютер чистый, личную базу я восстановлю из приватной копии». Codex должен проверить Git и окружение, а не предполагать наличие программ.

## Секреты

Токены Telegram и другие секреты не входят ни в Git, ни в этот handoff. После запуска откройте **«Настройки»**, подключите личного бота BotFather и отправьте ему одно сообщение. Приложение проверит соединение и сохранит токен и идентификатор чата в Windows Credential Manager; в файлы проекта и журналы токен не записывается.