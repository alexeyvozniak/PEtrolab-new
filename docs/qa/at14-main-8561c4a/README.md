# PetroLab 2 для Windows x64 · 1.0.4

**Кандидат на приёмку.** [Скачать комплект Windows](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/artifacts/18411843470) до 11 января 2027 г. (16:31 UTC). Распакуйте архив полностью, откройте Review.html и проверьте контрольную сумму MSI до установки. Используйте пустой проект или отдельную копию. Сохраните отчёт после девяти заданий. Отдельно отметьте, какие из семи экранов можно использовать как новые эталоны.

[Код](https://github.com/alexeyvozniak/PEtrolab-new/commit/8561c4aad6de65f97ea12dafbe02a1ad814f04cf) · [Установка и оба обновления](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52984074109) · [14 сценариев установленной версии](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061) · [Сравнение снимков](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931602)

SHA-256 установщика `3858cbac433accc5d94845f213096ac190820feb18f0283d96a51a9fe993b266`. MSI без цифровой подписи. Проверки выполнены на тестовых данных. Рабочие книги диска O не использовались.

[В #154](https://github.com/alexeyvozniak/PEtrolab-new/pull/154) исправлена ошибка открытия сентябрьской базы с альтернативной схемой 15. При совпадении структуры и пустых дополнительных таблицах программа создаёт резервную копию и обновляет проект до схемы 28. Если старые расширения содержат данные, требуется отдельный перенос. При работе с восстановленной копией сохраняйте её отдельно от проекта по умолчанию. Изменения между этими проектами автоматически не переносятся.

[В #153](https://github.com/alexeyvozniak/PEtrolab-new/pull/153) исправлены переходы к публикациям и переносу проекта. В установленном приложении проверены 32 шага обучения, возврат фокуса и неизменность базы при просмотре. В проекте из 1.0.1 обе пары E01/S01 и E02/S02 появились без повторного импорта.

| Срез | Наблюдения на 1.0.4 | Журнал |
|---|---|---|
| 1. Поставка | Чистая установка, окно, служба и удаление | [build](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52984074109/job/164050098022) |
| 2. Миграции | Два запуска со схемой 15 по пути по умолчанию, сверка резервной копии и ячеек. Обновление с 0.1.6 и пробное обновление. Отдельно проверены номера EPMA и SIMS при переходе с 1.0.1 | [september](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931775) · [upgrade_points](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931789) |
| 3. Excel и качество | Проверена блокировка формулы в B3. Повторные заголовки Ni с wt.% и ppm сохранены раздельно | [excel](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931785) · [mixed](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931903) |
| 4. Очередь | Проверены откат очереди и сохранённый рецепт | [garnet](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931779) |
| 5. Физические образцы | Сверена группировка образцов | [filters](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931773) |
| 6. Анализы и фильтры | На четырёх листах до и после открытия совпали 120 000 ячеек в 10 000 анализов. Четыре значения ниже предела обнаружения | [large](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931600) · [filters](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931773) |
| 7. Отбор и группы | Проверены состав группы и выбор на разных страницах | [groups](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931799) · [large](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931600) |
| 8. Правки и экспорт | Проверены конфликт при правке Excel, история значений и выгрузка CSV/XLSX | [groups](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931799) · [ternary](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931836) |
| 9. Поиск и обзор | Проверены запросы с изотопами и переход к исходным данным | [routes](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931703) |
| 10. Диаграммы | Тройные координаты, отношения, AFM, APFU пироксена, РЗЭ и мультиэлементные спектры | [ternary](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931836) · [groups](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931799) |
| 11. Видимость | Проверены скрытие и возврат данных | [routes](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931703) |
| 12. Раскладки и экспорт | Проверены поля, повторное открытие и SVG | [screens](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931602) · [routes](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931703) |
| 13. Связи | Проверены связи с публикацией и DOI | [garnet](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931779) |
| 14. Шлифы и фото | Проверен переход от фотографии через аналитическую точку к анализу на диаграмме | [routes](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931703) |
| 15. Научные расчёты | Титанистый гранат с суммарным железом, разделение по Droop на 12 O, сравнение версий оливина. По 9 составам получены 3 уверенных, 5 неуверенных результатов и один случай недостаточных данных. Проверены 4 карточки | [garnet](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931779) · [archive](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931742) · [minerals](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931735) |
| 16. Статистика | Сравнение групп, проверка совместимости данных и кластеризация | [screens](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931602) |
| 17. Публикации | Проверены 7 файлов, 54 исходные ячейки и 96 нормированных точек, встроенный шрифт PDF | [groups](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931799) |
| 18. Рабочие состояния и перенос | Проверены восстановление архива и доступ к проекту без старых путей | [archive](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931742) · [ternary](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931836) |
| 19. Комплексная приёмка | Проверены обучение до SVG, масштаб Windows и ширина WebView 390 px. Ждём независимый отчёт и решение по семи экранам | [routes](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931703) · [dpi](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931786) · [archive](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164636931742) |
| 20. Выпуск Windows | Сформирован комплект проверки. Публикация ожидает приёмки | [kit](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/53165944061/job/164638243150) |

## Контрольные данные

- Книга на 10 000 анализов, SHA-256 `c647bc5a38c1bac0a3426c30e3eae3cb07a46317701e9ec2a8f6d3c8a1741d5f`. До и после открытия совпали 120 000 ячеек, четыре значения ниже предела и контрольная сумма привязок `8de2280320ec4b9cf079c651990f5109348be546c05da6fd0db9ab90ad79c70d`.
- У образца S1 проверены A1 (E01, S01) и A2 (E02, S02). F3 — ноль EPMA в wt.%, H3 — <0.02 SIMS в ppm.
- Для Lithos проверены семь файлов, 54 исходные ячейки, 96 нормированных точек и встроенный шрифт PDF.
- [При переходе с 0.1.6](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52984074109/job/164062405657) сохранены четыре анализа и восемь измерений, проверены резервная копия и исходник. [Обычное обновление](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52984074109/job/164062405589) также прошло.

## Что требует решения

- Независимая проверка на этом MSI по Review.html. При ошибке привязки, повреждении исходника или недоступности основного маршрута выпуск останавливается.
- В Screens.html слева сохранившиеся фрагменты прежних эталонов, справа полные снимки 1.0.4. У длинных идентификаторов в таблице статистики есть переносы. Эталоны не заменялись.
- Перемещение между мониторами с разным масштабом не проверено. Проверка 390 px касается отдельных разделов WebView. В меню сохранилась подпись Desktop v2 alpha. Идентификация доступна при импорте и в карточке анализа. Химия пород остаётся пилотной.
- Перенос личных таблиц с диска O запланирован после выпуска. Сохранить путь, лист, диапазон и контекст каталога. Не выводить из папок фактический состав, метод или форму железа. Проверить дубли и спорные единицы до записи, затем сверить результаты по исходным ячейкам после перезапуска.
