# PetroLab 2 для Windows x64 · 1.0.3

**Кандидат на приёмку.** [Скачать комплект Windows](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/artifacts/18196932316) до 9 января 2027 г. (00:25 UTC). Распакуйте архив полностью, откройте Review.html и проверьте контрольную сумму MSI до установки. Используйте пустой проект или отдельную копию. Сохраните отчёт после девяти заданий. Отдельно отметьте, какие из семи экранов можно использовать как новые эталоны.

[Код](https://github.com/alexeyvozniak/PEtrolab-new/commit/b8a01922c984d148a5ee8b4028c04e555a78aeb2) · [Установка и оба обновления](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52640123119) · [13 сценариев установленной версии](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202) · [Сравнение снимков](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916271036)

SHA-256 установщика `5b2362b3a05301cee38180af098bfa6652a7d7e842613faaba1add699bdc248a`. MSI без цифровой подписи. Проверки выполнены на тестовых данных. Рабочие книги диска O не использовались.

[В #153](https://github.com/alexeyvozniak/PEtrolab-new/pull/153) исправлены переходы к публикациям и переносу проекта. В установленном приложении проверены 32 шага обучения, возврат фокуса и неизменность базы при просмотре. В проекте из 1.0.1 обе пары E01/S01 и E02/S02 появились без повторного импорта.

| Срез | Наблюдения на 1.0.3 | Журнал |
|---|---|---|
| 1. Поставка | Чистая установка, окно, служба и удаление | [build](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52640123119/job/162899572042) |
| 2. Миграции | Обновление с 0.1.6 и пробное обновление. Отдельно проверены номера EPMA и SIMS при переходе с 1.0.1 | [upgrade_points](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916271098) |
| 3. Excel и качество | Проверена блокировка формулы в B3. Повторные заголовки Ni с wt.% и ppm сохранены раздельно | [excel](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916271039) · [mixed](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916271253) |
| 4. Очередь | Проверены откат очереди и сохранённый рецепт | [garnet](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916270956) |
| 5. Физические образцы | Сверена группировка образцов | [filters](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916271097) |
| 6. Анализы и фильтры | На четырёх листах до и после открытия совпали 120 000 ячеек в 10 000 анализов. Четыре значения ниже предела обнаружения | [large](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916270934) · [filters](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916271097) |
| 7. Отбор и группы | Проверены состав группы и выбор на разных страницах | [groups](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916271054) · [large](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916270934) |
| 8. Правки и экспорт | Проверены конфликт при правке Excel, история значений и выгрузка CSV/XLSX | [groups](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916271054) · [ternary](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916270943) |
| 9. Поиск и обзор | Проверены запросы с изотопами и переход к исходным данным | [routes](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916271015) |
| 10. Диаграммы | Тройные координаты, отношения, AFM, APFU пироксена, РЗЭ и мультиэлементные спектры | [ternary](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916270943) · [groups](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916271054) |
| 11. Видимость | Проверены скрытие и возврат данных | [routes](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916271015) |
| 12. Раскладки и экспорт | Проверены поля, повторное открытие и SVG | [screens](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916271036) · [routes](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916271015) |
| 13. Связи | Проверены связи с публикацией и DOI | [garnet](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916270956) |
| 14. Шлифы и фото | Проверен переход от фотографии через аналитическую точку к анализу на диаграмме | [routes](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916271015) |
| 15. Научные расчёты | Титанистый гранат с суммарным железом, разделение по Droop на 12 O, сравнение версий оливина. По 9 составам получены 3 уверенных, 5 неуверенных результатов и один случай недостаточных данных. Проверены 4 карточки | [garnet](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916270956) · [archive](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916270958) · [minerals](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916271203) |
| 16. Статистика | Сравнение групп, проверка совместимости данных и кластеризация | [screens](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916271036) |
| 17. Публикации | Проверены 7 файлов, 54 исходные ячейки и 96 нормированных точек, встроенный шрифт PDF | [groups](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916271054) |
| 18. Рабочие состояния и перенос | Проверены восстановление архива и доступ к проекту без старых путей | [archive](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916270958) · [ternary](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916270943) |
| 19. Комплексная приёмка | Проверены обучение до SVG, масштаб Windows и ширина WebView 390 px. Ждём независимый отчёт и решение по семи экранам | [routes](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916271015) · [dpi](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916271050) · [archive](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162916270958) |
| 20. Выпуск Windows | Сформирован комплект проверки. Публикация ожидает приёмки | [kit](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52645076202/job/162917612320) |

## Контрольные данные

- Книга на 10 000 анализов, SHA-256 `509ddcfce4eea4c13b1baf9459af540c7715a74226400259518e8dd7d17d304a`. До и после открытия совпали 120 000 ячеек, четыре значения ниже предела и контрольная сумма привязок `8de2280320ec4b9cf079c651990f5109348be546c05da6fd0db9ab90ad79c70d`.
- У образца S1 проверены A1 (E01, S01) и A2 (E02, S02). F3 — ноль EPMA в wt.%, H3 — <0.02 SIMS в ppm.
- Для Lithos проверены семь файлов, 54 исходные ячейки, 96 нормированных точек и встроенный шрифт PDF.
- [При переходе с 0.1.6](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52640123119/job/162910264043) сохранены четыре анализа и восемь измерений, проверены резервная копия и исходник. [Обычное обновление](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52640123119/job/162910264069) также прошло.

## Что требует решения

- Независимая проверка на этом MSI по Review.html. При ошибке привязки, повреждении исходника или недоступности основного маршрута выпуск останавливается.
- В Screens.html слева сохранившиеся фрагменты прежних эталонов, справа полные снимки 1.0.3. У длинных идентификаторов в таблице статистики есть переносы. Эталоны не заменялись.
- Перемещение между мониторами с разным масштабом не проверено. Проверка 390 px касается отдельных разделов WebView. В меню сохранилась подпись Desktop v2 alpha. Идентификация доступна при импорте и в карточке анализа. Химия пород остаётся пилотной.
- Перенос личных таблиц с диска O запланирован после выпуска. Сохранить путь, лист, диапазон и контекст каталога. Не выводить из папок фактический состав, метод или форму железа. Проверить дубли и спорные единицы до записи, затем сверить результаты по исходным ячейкам после перезапуска.
