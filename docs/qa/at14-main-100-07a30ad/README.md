# AT-13/14. Windows 1.0.0 из main

Кандидат `07a30ad` прошёл чистую установку, репетицию обновления и исторический переход с 0.1.6. SHA-256 отдельно скачанного итогового MSI совпал с хешем чистой установки. При сверке с `main` на коммите `253c97a` различия были только в документации. [Установщик](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/47513848851/artifacts/15930897422) · [Прогон](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/47513848851) · [Метаданные](build-info.json).

В историческом сценарии проект из 0.1.6 обновился со схемы 8 до 25. Сверены четыре анализа, восемь измерений, резервная копия и исходная таблица. После удаления приложения проект сохранился. [Окно после обновления](AT-13-installed-historical-upgrade.png) · [Протокол](historical.json) · [Журнал GitHub](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/47513848851/job/145660797014).

При обычном обновлении рабочая группа и обе сохранённые панели восстановили пять ожидаемых Analysis ID. [Диаграммы](AT-14-upgrade-saved-plots.png) · [Протокол](rehearsal.json).
