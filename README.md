# PetroLab Desktop v2

Новая настольная версия PetroLab для воспроизводимой работы с геологическими и геохимическими данными.

Desktop v2 находится в разработке. В навигации доступны импорт, анализы, поиск, образцы, связи, изображения, построение, статистика и публикации. Реализованные сценарии и открытые условия выпуска перечислены в [плане из 20 срезов](docs/product/RELEASE_20_SLICES.md).

[Начать работу с PetroLab](docs/QUICK_START.md) — короткая инструкция от первой таблицы до диаграммы, экспорта и переноса проекта.

[Первое занятие с подсказками](docs/TRAINING.md) — от учебной таблицы с двумя анализами флогопита до рисунка SVG.

## Что уже зафиксировано

- утверждены основные состояния «Обзор», «Импорт», «Анализы», «Образец», «Шлифы», «Поиск», «Построение», «Статистика» и «Публикация»;
- Selection, Work Group, Source, Generation, Filter и Plot Specification являются разными сущностями;
- сохранённая легенда не меняется от текущего Selection: выбранное накладывается зелёным контуром;
- таблица «Анализы» фильтруется по любой колонке, закрепляет выбранные строки сверху и позволяет обратимо скрывать выбросы на графиках;
- рабочее поле построения поддерживает 6, 8 и более связанных диаграмм с вертикальной прокруткой;
- точки и прямоугольные области на шлифе могут связываться с Analysis и Media Asset при любом масштабе изображения;
- Streamlit v1 остаётся отдельной стабильной версией и не меняется этим проектом.
- завершён legacy-аудит Streamlit v1 `e7bf36f`: научные и рабочие контракты перенесены в спецификацию без копирования старой page/session-state архитектуры.

## Целевая архитектура

```text
React UI → Tauri commands → Python child process → Scientific core + SQLite
```

React отображает проекции данных и пользовательское состояние. Tauri запускает приложение, управляет локальным Python-процессом и системными диалогами. Python владеет доменной моделью, валидацией, импортом, расчётами, provenance и транзакциями SQLite. Подробности: [docs/architecture/ARCHITECTURE.md](docs/architecture/ARCHITECTURE.md).

## Источники истины

1. [Научные правила](docs/product/SCIENTIFIC_RULES.md)
2. [Доменная модель](docs/product/DOMAIN_MODEL.md)
3. [Пользовательские сценарии](docs/product/USER_SCENARIOS.md) и [приёмочные тесты](docs/product/UI_ACCEPTANCE.md)
4. [Дизайн-система](docs/product/DESIGN_SYSTEM.md) и [утверждённые экраны](docs/design/reference/)
5. ADR и техническая реализация

Порядок vertical slices зафиксирован в [DESKTOP_V2_IMPLEMENTATION_SEQUENCE.md](docs/product/DESKTOP_V2_IMPLEMENTATION_SEQUENCE.md), а обязательные независимые научные проверки — в [SCIENTIFIC_BENCHMARK_PLAN.md](docs/product/SCIENTIFIC_BENCHMARK_PLAN.md).

## Проверка фундамента

В PowerShell из корня репозитория:

```powershell
python scripts/validate_contracts.py
$env:PYTHONPATH = "$PWD/src"
python -m unittest discover -s tests
```

Явный `PYTHONPATH` нужен, чтобы тесты использовали этот checkout, а не установленную ранее копию пакета. Задача VS Code `PetroLab: Python tests` задаёт его автоматически.

## Установка на Windows x64

1. Для опубликованной версии скачайте установщик MSI и `build-info.json` в разделе [GitHub Releases](https://github.com/alexeyvozniak/PEtrolab-new/releases). Для проверочной сборки войдите в GitHub, выберите [успешный прогон Windows из `main`](https://github.com/alexeyvozniak/PEtrolab-new/actions/workflows/windows-test-build.yml?query=branch%3Amain+is%3Asuccess) и скачайте архив `PetroLab-Windows-verified-MSI-<коммит>` в разделе **Artifacts**.
2. Соберите MSI и `build-info.json` в одной папке. Для проверочной сборки оба файла находятся в скачанном архиве. Сверьте SHA-256 по командам ниже и запустите MSI, указанный в `build-info.json`.
3. Откройте PetroLab из меню «Пуск». При переезде на другой компьютер восстановите проект отдельно по инструкции ниже.

## Перенос проекта на другой компьютер

Закройте PetroLab. В PowerShell из каталога приложения укажите путь к своей базе и создайте архив. Уровень `full` включает базу, исходные таблицы и изображения. Для переноса только базы используйте `project`, для базы с таблицами — `project_sources`.

```powershell
$project = Join-Path $env:APPDATA 'org.petrolab.desktop\petrolab-v2.sqlite'
$check = .\binaries\petrolab-service.exe archive check-export $project --level full | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Не удалось проверить состав проекта' }
if (-not $check.ready) {
    $check.assets | Where-Object { $_.status -ne 'ready' } | Format-Table name, path, status
    throw 'Проверьте доступность файлов и размер проекта'
}
.\binaries\petrolab-service.exe archive export $project 'D:\PetroLab.petrolab' --level full
```

Скопируйте архив на другой компьютер. В PowerShell из каталога установленного PetroLab укажите новый каталог проекта и запустите приложение с базой, которую вернуло восстановление:

```powershell
.\binaries\petrolab-service.exe archive inspect 'D:\PetroLab.petrolab'
if ($LASTEXITCODE -ne 0) { throw 'Проверка архива завершилась ошибкой' }
$result = .\binaries\petrolab-service.exe archive restore 'D:\PetroLab.petrolab' 'D:\PetroLab-Project'
if ($LASTEXITCODE -ne 0) { throw 'Восстановление проекта завершилось ошибкой' }
$env:PETROLAB_PROJECT_DATABASE = ($result | ConvertFrom-Json).project_database_path
.\petrolab-desktop.exe
```

Обычный запуск из меню «Пуск» открывает базу по умолчанию в `%APPDATA%\org.petrolab.desktop\petrolab-v2.sqlite`. Из пустого «Обзора» можно нажать **Открыть существующий проект** и выбрать восстановленный файл .sqlite. Проект откроется в отдельном окне. Из заполненного проекта доступен запуск через PowerShell, как в примере выше.

## Проверочная сборка Windows

В успешном прогоне [Windows test build](https://github.com/alexeyvozniak/PEtrolab-new/actions/workflows/windows-test-build.yml) архив `PetroLab-Windows-verified-MSI-<коммит>` появляется после чистой установки и обновления одним и тем же MSI. В нём находятся MSI, контрольная сумма `SHA256SUMS.txt` и `build-info.json` с номером прогона и коммитом. Для проверки скачанного MSI из папки архива выполните:

```powershell
$candidateInfo = Get-Content -LiteralPath build-info.json -Raw | ConvertFrom-Json
$actualHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $candidateInfo.installer).Hash
if ($actualHash -ne $candidateInfo.sha256) { throw 'Контрольная сумма MSI не совпала' }
```

### Подготовка GitHub Releases

Чтобы повторить оба теста обновления без смены версии, добавьте отдельной строкой в конце сообщения коммита `PetroLab-Historical-Upgrade: true`. Перед этой строкой оставьте пустую строку. При squash-слиянии укажите её в итоговом сообщении. GitHub Actions проверяет последний коммит при отправке в `main`. Эта пометка запускает дополнительную проверку и не публикует релиз.

Повышение версии приложения в `main` автоматически запускает `Windows test build` с обоими сценариями обновления. Если нужен отдельный прогон, запустите его вручную из `main` с включённым `historical_upgrade`. После успешной чистой установки и обоих тестов обновления создайте тег версии на проверенном коммите. В Actions запустите `Prepare Windows release draft` на `main` с тегом и номером прогона. Задание сверит версию, коммит, попытку сборки, оба сценария обновления и SHA-256, затем приложит MSI, `SHA256SUMS.txt` и `build-info.json` к черновику. Перед публикацией сверьте заметки и добавьте известные ограничения выпуска.

Архив `PetroLab-Windows-test-<коммит>` также содержит тестовый NSIS. Проверки установки и удаления в этом workflow выполняются для MSI.
