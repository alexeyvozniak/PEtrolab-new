# AT-15. Размеры окна и визуальные эталоны

## Граница таблицы и диаграмм на большом наборе

После импорта четырёх листов с 10 000 анализов центральная таблица при ширине 1440 px заходила в правую колонку на 82 px. Один заголовок и поле фильтра перекрывали первую диаграмму. Указана явная ширина внутренней колонки таблицы. Команды над ней переносятся при нехватке места.

В нативном окне Windows сверены размеры WebView 1280×800, 1440×900 и 1920×1080 при масштабе 1×. Заголовки и команды помещаются в центральной колонке, обе диаграммы видны справа. На 1280 и 1440 px горизонтальная прокрутка открывает оставшиеся колонки и оставляет столбец отбора у левой границы. Диаграммы при этом сохраняют положение. Исходный XLSX совпал побайтово, хеш 120 000 измерений совпал с независимым прогоном импорта.

С эталоном сверены границы таблицы и правой области диаграмм. В текущем окне ширина областей зависит от боковой навигации PetroLab. [Эталон](../design/reference/screens/analyses-approved-v1.png) · [До исправления](screenshots/at15-analyses-boundary/AT-15-1440x900-before.png) · [1280×800](screenshots/at15-analyses-boundary/AT-15-1280x800-analyses.png) · [1440×900](screenshots/at15-analyses-boundary/AT-15-1440x900-analyses.png) · [1920×1080](screenshots/at15-analyses-boundary/AT-15-1920x1080-analyses.png) · [Замеры до](screenshots/at15-analyses-boundary/before.json) · [Замеры после](screenshots/at15-analyses-boundary/acceptance.json)

## Масштаб отрисовки и клавиатура

На мониторе 1920×1080 отдельно проверен фактический системный масштаб Windows 100%, 125% и 150%. Стартовая рамка кандидата выходила за рабочую область. После исправления рамка в окне разработки поместилась при всех трёх масштабах. [Нативные замеры до и после](at15-system-dpi/README.md)

В Windows WebView проверены параметры 1536×864 при 1,25× и 1280×720 при 1,50×. Оба снимка имеют размер 1920×1080 пикселей. Команды и область прокрутки остаются внутри центральной колонки. Два предпросмотра диаграмм видны справа. Это эмуляция масштаба отрисовки. Проверка системного DPI и переноса окна между мониторами остаётся открытой. [125%](screenshots/at15-render-scale/AT-15-render-scale-125.png) · [150%](screenshots/at15-render-scale/AT-15-render-scale-150.png)

При 150% пробел отметил A0000001. Ctrl+F перевёл фокус в поиск. Фильтр по A0000002 скрыл отмеченную строку. Esc в поиске восстановил строку с прежним отбором. Стрелка вниз открыла A0000002 в инспекторе и сохранила A0000001 в отборе. Ctrl+K открыл быстрые команды с фокусом в поиске, Esc закрыл диалог. Исходная книга осталась побайтово прежней. [Фильтр](screenshots/at15-render-scale/AT-16-keyboard-filter.png) · [Быстрые команды](screenshots/at15-render-scale/AT-15-keyboard-commands.png) · [Замеры](screenshots/at15-render-scale/scaled-acceptance.json)

## Предыдущие замеры

Проверены «Обзор», «Анализы», «Поиск» и «Построение» в локальной нативной сборке Windows с KDE. Проект содержал семь синтетических анализов, два типа диаграмм и один источник CSV. Размеры заданы для области WebView при масштабе 1×. У нативного окна задан минимум 1180×800. Размер 390×844 проверен эмуляцией WebView. Исходный CSV совпал побайтово.

| Область WebView | «Обзор» | «Анализы» | «Поиск» | «Построение» |
| --- | --- | --- | --- | --- |
| 390×844 | [Снимок](screenshots/at15-native-viewports/AT-15-390x844-overview.png) | [Снимок](screenshots/at15-native-viewports/AT-15-390x844-analyses.png) | [Снимок](screenshots/at15-native-viewports/AT-15-390x844-search.png) | [Снимок](screenshots/at15-native-viewports/AT-15-390x844-plots.png) |
| 1280×800 | [Снимок](screenshots/at15-native-viewports/AT-15-1280x800-overview.png) | [Снимок](screenshots/at15-native-viewports/AT-15-1280x800-analyses.png) | [Снимок](screenshots/at15-native-viewports/AT-15-1280x800-search.png) | [Снимок](screenshots/at15-native-viewports/AT-15-1280x800-plots.png) |
| 1440×900 | [Снимок](screenshots/at15-native-viewports/AT-15-1440x900-overview.png) | [Снимок](screenshots/at15-native-viewports/AT-15-1440x900-analyses.png) | [Снимок](screenshots/at15-native-viewports/AT-15-1440x900-search.png) | [Снимок](screenshots/at15-native-viewports/AT-15-1440x900-plots.png) |
| 1920×1080 | [Снимок](screenshots/at15-native-viewports/AT-15-1920x1080-overview.png) | [Снимок](screenshots/at15-native-viewports/AT-15-1920x1080-analyses.png) | [Снимок](screenshots/at15-native-viewports/AT-15-1920x1080-search.png) | [Снимок](screenshots/at15-native-viewports/AT-15-1920x1080-plots.png) |

## Наблюдения

- Во всех трёх настольных размерах страницы укладываются по ширине. При 1280×800 команды построения переносятся на вторую строку, обе панели и действия отбора остаются видимыми. В таблице анализов при этой ширине измерения доступны через внутреннюю прокрутку таблицы.
- На 390×844 фактическая ширина страницы во всех случаях составляет 980 px. Правая граница общей кнопки «Добавить данные» находится на 720 px. В «Анализах» начальный экран показывает навигацию и фильтры, а таблица оказывается за правой границей. [Замеры](screenshots/at15-native-viewports/acceptance.json)
- По сравнению с полноразмерным эталоном «Построение» сохраняет общий левый навигатор приложения. Он занимает 205 px при 1280×800 и 238 px при 1440×900. Эталон использует эту область под раскладку и инструменты диаграмм. В проверенном «Обзоре» лента и план работы расположены в ожидаемых областях, при этом фон, группировка навигации и заголовок отличаются от эталона. [Построение](../design/reference/screens/plotting-approved-v1.png) · [Обзор](../design/reference/screens/overview-active-v1.png)

## Состояние эталонов

Из 36 PNG в каталоге эталонов 29 загрузились, семь содержат повреждённые данные изображения. Повреждение подтверждено декодированием PNG.

- `plotting-layers-fields-approved-v1.png`
- `statistics-clustering-result-approved-v1.png`
- `statistics-comparison-result-approved-v1.png`
- `statistics-data-review-approved-v1.png`
- `statistics-data-review-domain-guard-approved-v1.png`
- `statistics-guided-method-approved-v1.png`
- `statistics-task-approved-v1.png`

Для всех семи файлов из блоков с корректной контрольной суммой извлечены верхние 253–349 строк. Фрагменты и ссылки на снимки соответствующих состояний сохранены отдельно. Они позволяют сверить верхнюю часть экрана, для полной компоновки нужны оригиналы или отдельно утверждённые эталоны. [Фрагменты и сравнение](at15-original-reference-fragments/README.md)

## Дополнительные состояния в сборке `2cd7363`

В нативном приложении Windows проверены шесть состояний пяти разделов. Тестовый проект содержит семь синтетических анализов, назначенных одному образцу, аналитическую точку из двух анализов, размеченное синтетическое PNG и рабочую группу. Для статистики проверены два признака, для публикаций добавлена фигура из «Построения». Записи анализов, исходный CSV и PNG совпали до и после проверки. [Прямоугольники элементов и SHA-256](screenshots/at15-secondary-native-viewports/acceptance.json)

| Состояние | 390×844 | 1280×800 | 1440×900 | 1920×1080 |
| --- | --- | --- | --- | --- |
| Карточка образца | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-390x844-sample.png) | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-1280x800-sample.png) | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-1440x900-sample.png) | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-1920x1080-sample.png) |
| Точки и связи образца | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-390x844-links.png) | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-1280x800-links.png) | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-1440x900-links.png) | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-1920x1080-links.png) |
| Изображение с открытой панелью привязки | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-390x844-images.png) | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-1280x800-images.png) | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-1440x900-images.png) | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-1920x1080-images.png) |
| Статистика · выбор задачи | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-390x844-statistics-task.png) | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-1280x800-statistics-task.png) | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-1440x900-statistics-task.png) | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-1920x1080-statistics-task.png) |
| Статистика · проверенный набор данных | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-390x844-statistics-data.png) | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-1280x800-statistics-data.png) | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-1440x900-statistics-data.png) | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-1920x1080-statistics-data.png) |
| Публикации · пакет с фигурой | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-390x844-publication.png) | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-1280x800-publication.png) | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-1440x900-publication.png) | [Снимок](screenshots/at15-secondary-native-viewports/AT-15-1920x1080-publication.png) |

- В трёх настольных размерах измеренные элементы полностью помещаются по ширине и выше нижней границы окна. В число проверенных элементов вошли переключатель образца, панель анализов точки, масштаб снимка, проверка статистического набора и предпросмотр пакета.
- При ширине 390 px все шесть страниц занимают 980 px. Для действия «Проверить данные» правая граница находится на 418 px, для действия «Проверить пакет» на 607 px, для масштаба снимка на 647 px. В «Связях» заголовок карточки анализов выбранной точки выходит за границу окна до 943 px.
- В «Образцах» паспорт, связанные данные, заметки и изображения занимают ожидаемые области. Изображения открываются из списка, в эталоне они сразу видны в галерее. [Эталон образца](../design/reference/screens/sample-overview-approved-v1.png)
- «Связи» открывают точки текущего образца и форму ручной привязки. Утверждённый экран предусматривает реестр всех созданных точек проекта с фильтрами и инспектором. В «Изображениях» доступны просмотр, масштаб и отдельная панель привязки, список шлифов слева из эталона пока отсутствует. [Эталон реестра](../design/reference/screens/analysis-linking-registry-v1.png) · [Эталон привязки снимков](../design/reference/screens/thin-sections-media-attachment-v1.png)
- В «Публикациях» видны три ожидаемые области — библиотека, состав и проверка с фигурой. Профиль журнала расположен внутри состава, а в эталоне вынесен над рабочими колонками. Для двух состояний «Статистики» проверена фактическая компоновка, PNG-эталоны требуют восстановления. [Эталон пакета](../design/reference/screens/publication-package-approved-v1.png)

Сценарий остаётся открыт. Нужны согласованная узкая компоновка, оригиналы семи эталонов, проверка остальных утверждённых состояний и отдельная проверка системного масштабирования Windows. [Кандидат компоновки 390 px](../design/reference/screens/compact-workspaces-candidate.md)

## Профиль журнала над рабочими областями

В нативной сборке проверены пустой пакет и пакет Lithos с фигурой. Профиль и ширина стоят рядом над библиотекой, составом и предпросмотром. При смене ширины с 90 на 180 мм проверка выявляет несовпадение с фигурой. При возврате на 90 мм проверка проходит, подпись и исходные анализы сохраняются. На 1280×800, 1440×900 и 1920×1080 все колонки укладываются по ширине. При эмуляции 390×844 ширина страницы составляет 980 px. [Пустой пакет](screenshots/at15-publication-profile/AT-15-publication-profile-empty.png) · [Ошибка ширины](screenshots/at15-publication-profile/AT-15-publication-profile-width-error.png) · [1280×800](screenshots/at15-publication-profile/AT-15-1280x800-publication-profile.png) · [1440×900](screenshots/at15-publication-profile/AT-15-1440x900-publication-profile.png) · [1920×1080](screenshots/at15-publication-profile/AT-15-1920x1080-publication-profile.png) · [390×844](screenshots/at15-publication-profile/AT-15-390x844-publication-profile.png) · [Замеры](screenshots/at15-publication-profile/acceptance.json).

## Раскладка, восстановленная в кандидате Windows 1.0.0

В приложении из MSI, прошедшего чистую установку и оба сценария обновления, открыт архив 0.1.8. Пара панелей восстановила те же видимые анализы и скрытый источник. Сравнение SQLite подтвердило точное совпадение записей четырёх анализов, двенадцати измерений, ячеек, рецептов, рабочего состояния, раскладки и представления таблицы. Включённые CSV совпали по SHA-256. [Проверенный MSI](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/47302811938/artifacts/15827330659) · [Восстановленная раскладка](at15-at34-windows-100/AT-34-candidate-100-restored-panels.png) · [Сверка архива](at15-at34-windows-100/archive-data-acceptance.json)

В WebView проверены область 1536×864 при масштабе 125% и 1280×720 при 150%. Обе панели и команды добавления и выгрузки помещаются по ширине. При 150% нижние подписи диаграмм видны после вертикальной прокрутки. После закрытия окна SHA-256 базы совпал. Измерялась эмуляция масштаба отрисовки, системный DPI и перенос между мониторами остаются в приёмке. [125%](at15-at34-windows-100/AT-15-1.0-restored-plot-125.png) · [150%](at15-at34-windows-100/AT-15-1.0-restored-plot-150.png) · [150% после прокрутки](at15-at34-windows-100/AT-15-1.0-restored-plot-150-axes.png) · [Замеры](at15-at34-windows-100/native-render-scale-acceptance.json)
