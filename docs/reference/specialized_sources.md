# Специализированные справочные пакеты: прототип загрузки

Эта утилита создаёт только внешние пакеты manifest.json + analyses.ndjson. Она не импортирует или изменяет пользовательские Analyses, не меняет проект/БД и не нормирует данные. У каждого пакета отдельная лицензия, версия и цитата, координаты исходных данных, SHA-256 исходника (в source_metadata.original_raw_sha256) и NDJSON. Для всех пакетов необходимо сохранять атрибуцию и отмечать преобразования. Сами рабочие исходники и выходные каталоги вне Git.

## Проверенные исходники (1 января 2027)

| Пакет | Источник и лицензия | Проверено |
|---|---|---|
| Grib S1 | [Smit et al. 2025, Supplementary file 2](https://doi.org/10.1007/s00710-024-00879-w), CC BY 4.0 | 64 усреднённых состава минералов (17 ol, 16 opx, 17 grt, 14 cpx), 17 реконструкций whole-rock отдельно, 4 пустых фазовых строки исключены. Ни один агрегат не считать индивидуальной точкой. |
| Grib S2 | та же книга | 31 столбец минерал/ксенолит (17 grt, 14 cpx), 34 элемента ppm. Один '< 0.1' сохраняется как цензурированное значение; тире не означает ноль, точный DL не угадывается. |
| Grib S3/S4 | та же книга | 17 отдельных навесок отобранного оливина: PGE ppb + Re–Os ratios, погрешности 2s в метаданных. S3 P–T и неаналитические вычисления S4 вынесены в отдельный JSON, не сравниваются как измерения. |
| Odikhincha | [Kostitsyn et al. 2023, Table 3](https://link.springer.com/article/10.1134/S0016702923120030/tables/3), CC BY 4.0 | 5 calcite и 17 phlogopite записей, включая части кристаллов и промытые уксусной кислотой L-фракции. Таблица содержит измеренное, не начальное 87Sr/86Sr; авторами отмечена нарушенность изотопной системы. |

Гриб: [точная ссылка на 33 518 байт XLSX](https://media.springernature.com/original/springer-static/esm/art%3A10.1007%2Fs00710-024-00879-w/MediaObjects/710_2024_879_MOESM2_ESM.xlsx). SHA256: 1dceea94bc36225eb9a40e9141234eda6540b4984fae58dd519c484b778fde65. Иные хеши остановят преобразование для повторной сверки. В методике FeO определено как общее железо, поэтому canonical FeOt; исходное название остаётся FeO.

Сохранить исходные материалы с официальных страниц (XLSX Grib и HTML таблицы Odikhincha), затем из корня:

```sh
python scripts/stage_specialized_reference.py grib --source /path/to/710_2024_879_MOESM2_ESM.xlsx --output-dir /path/to/staged
python scripts/stage_specialized_reference.py odikhincha --source /path/to/odikh-table3.html --output-dir /path/to/staged
python -m unittest discover -s tests -p test_specialized_reference_staging.py
```

Unit-тест Odikhincha использует только лицензированную таблицу, извлечённую с официальной страницы, без сайта/графики. Другие искусственные мини-таблицы используются исключительно в unit-тестах. На стадии разработки проверены полномасштабные источники вручную.

## Alberta: ручная загрузка, не установлен

Официальные [описание AGS](https://ags.aer.ca/publications/all-publications/dig-2007-0008), [архив](https://static.ags.aer.ca/files/document/DIG/DIG_2007_0008.zip), [карточка Open Government Canada](https://open.canada.ca/data/en/dataset/b68bdb78-2a21-425d-9dba-653d25749a47), [метаданные](https://geodiscover.alberta.ca/geoportal/rest/metadata/item/2e8942fc36e54c7f82b86e45efba1a98/xml). Публичные метаданные содержат Open Government Licence – Alberta; атрибуция D. R. Eccles/AER-AGS, DIG 2007-0008. 4 285 заявленных анализов (897 гранатов, 533 cpx, 791 ol, 275 флогопитов, 870 spinel/chromite, 919 ilmenite). На 01.01.2027 оба адреса AGS HTTP 403 из среды исполнения; сами данные не получены, никакие строки этого набора не заявлены как загруженные. Не обходить 403.

Когда оригинал получен разрешённым способом, извлечь XLS/XLSX. В официальных метаданных описаны два аналитических листа (силикаты и оксиды); названия и заголовки не додумывать, сверить их с поставляемой документацией. Создать layout JSON **по реально проверенным заголовкам**, с SHA256 исходной книги. Структура (здесь условные имена и номера, не карта исходного файла):

```json
{
  "source_sha256": "<actual SHA-256>",
  "reviewed_no_formula_measurements": true,
  "sheets": [{
    "name": "<actual sheet>",
    "header_row": 1,
    "first_data_row": 2,
    "last_data_row": 100,
    "columns": {"phase": "<header>", "sample": "<header>", "grain": "<header>"},
    "phase_map": {"<as-reported-phlogopite>": "phlogopite"},
    "measurements": [{"header": "<verified header>", "field": "MgO", "unit": "wt.%"}]
  }]
}
```

Для XLS факт отсутствия формул в измерениях должен быть проверен отдельно, так как xlrd возвращает их кэш. Для FeO/FeOt явно проверить форму общего железа в документации. Только полноформатное совпадение всех шести количеств даст готовый package; при ошибке не подменять fixture. Команда:

```sh
python scripts/stage_specialized_reference.py alberta --source /path/to/original.xls --layout /path/to/reviewed-layout.json --output-dir /path/to/staged
```

## Только каталог, отключены для автоматической установки

* [GERM KdD](https://kdd.earthref.org/KdD/search/) — коэффициенты распределения, отдельный класс данных, не природный анализ; условия оптового переиздания не подтверждены.
* [traceDs](https://traceds.caltech.edu/home) — экспериментальные составы фаз, не природная выборка; требуется отдельный анализ прав и схемы.
* [GeoReM](https://georem.uni-goettingen.de/) — эталоны/референсные материалы, не природные популяции; не подтверждены условия переиздания.
* [Stachel diamond inclusion major](https://doi.org/10.7939/DVN/EJUE1G) и [trace](https://doi.org/10.7939/DVN/581P99) — права на конкретные файлы ещё не подтверждены.
* [Global mantle xenolith paired minerals](https://doi.org/10.5281/zenodo.21771046) — DataCite CC BY-SA 4.0, но отдельно сохранять ShareAlike и происхождение GEOROC-производных; не импортирован, сначала проверить файл и дедупликацию по исходным ссылкам.
