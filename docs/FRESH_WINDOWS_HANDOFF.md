# Перенос AI Laptop Hunter на чистый Windows-компьютер

Этот документ рассчитан на новый ноутбук без Git, Python, GitHub Desktop, PySide6 и других инструментов. Исходный код и личные данные восстанавливаются отдельно.

## Что где хранится

- Исходный код, миграции, тесты, документация и обезличенные seed-примеры: GitHub-репозиторий `Yessenamanov/codex-software-architect-senior-python-developer`.
- Полное исходное ТЗ: `docs/SRS.md` в репозитории.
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
4. Нажмите `Win+R`, откройте `%LOCALAPPDATA%\AI Laptop Hunter\backups` и скопируйте туда файл `*.sqlite3` из приватного архива.
5. Снова запустите приложение. На вкладке **«Резервные копии»** выберите перенесенную копию и выполните восстановление с подтверждением.
6. Откройте **«Диагностика»** и проверьте базу, миграции и последнюю резервную копию.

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

Скрипт создает локальную `.venv`, ставит только зависимости проекта и запускает проверки. OCR и браузерная интеграция намеренно не устанавливаются автоматически: они нужны после подтверждения внешнего OLX-контракта и проверки оборудования.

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

Токены Telegram и другие секреты не входят ни в Git, ни в этот handoff. Их нужно настроить заново через предусмотренное хранилище учетных данных ОС после реализации соответствующей интеграции.
