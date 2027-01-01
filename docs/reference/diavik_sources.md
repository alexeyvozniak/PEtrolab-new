# Diavik, Slave Craton (PANGAEA.975214)

[Официальная карточка набора](https://doi.org/10.1594/PANGAEA.975214), CC BY 4.0. Цитировать: Gose, Jürgen; Schmädicke, Esther; Stachel, Thomas (2025): Water in eclogite and pyroxenite xenoliths from the bottom 100 km of the Slave Craton (Canada) mantle root [dataset]. PANGAEA, doi:10.1594/PANGAEA.975214. [Научная статья](https://doi.org/10.1029/2024GC011922).

На 01.01.2027 скачаны и проверены все четыре XLSX; основа импорта — три первые. Не включать в Git сторонние бинарники. Точные значения SHA256 в `scripts/stage_diavik_reference.py`. При изменении исходника загрузчик остановится.

| Файл | Статус |
|---|---|
| [Campaign](https://download.pangaea.de/dataset/975214/files/DDM_-_Campaign_Data.xlsx) | 20 ксенолитов. В исходнике первоначальная классификация, в EPMA/ICP — уточнённая авторами; сохраняются обе, не заменять одну другой. |
| [EPMA](https://download.pangaea.de/dataset/975214/files/DDM_-_Microprobe_analyses.xlsx) | 45 средних: 20 garnet, 20 clinopyroxene, 5 orthopyroxene; 13 полей wt.% включая Total (calculated). Cations, XMg, end members исключены. FeO как обозначено авторами, без автоматического вывода о форме общего Fe или Fe²⁺. |
| [LA-ICP-MS](https://download.pangaea.de/dataset/975214/files/DDM_-_ICP-MS_analyses.xlsx) | 40 средних: 20 garnet + 20 clinopyroxene × 41 элемент ppm. 84 исходных `bdl` без опубликованного численного DL; не превращаются в 0. Два столбца Mean в каждом листе исключены, они сводят группы, а не новый образец. |
| [FTIR](https://download.pangaea.de/dataset/975214/files/DDM_-_FTIR_spectra_total_absorbances.xlsx) | 2 таблицы спектрального поглощения, не измеренные концентрации H₂O/водородная изотопия. Не входят в справочные пакеты; исходник остаётся отдельно. |

Всего 85 aggregate records, 2 225 слотов полей. Это не 85 независимых точек и не 2 225 числовых определений. EPMA и ICP не объединять на уровне произвольных точек; идентичные sample IDs сохраняются для осознанного сопоставления. Оба пакета проверены через reference.install/query в NDJSON: индивидуальные выборки по умолчанию пусты, при явном выборе aggregate доступны 20 garnet (CaO/MgO: 20 полных пар, La/Yb: 19).

```sh
python scripts/stage_diavik_reference.py --source-dir /path/to/diavik --output-dir /path/to/staged
python -m unittest discover -s tests -p test_diavik_reference_staging.py
```

Первая команда проверяет хеши официальных книг, сохраняет источник каждого числа до точной Excel-ячейки и отдельно выдаёт два пакета. Для проверки полных исходников в тесте установить переменную PETROLAB_DIAVIK_RAW_DIR с путём к лицензированным оригиналам. Иначе работают три автономных теста и помечается один пропуск.
