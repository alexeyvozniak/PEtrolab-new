# PetroLab 2 для Windows x64 · 1.0.2

**Кандидат на приёмку.** [Скачать комплект Windows](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/artifacts/18181387865) до 8 января 2027 г. Распакуйте архив полностью, откройте Review.html и проверьте контрольную сумму MSI до установки. Используйте пустой проект или отдельную копию. Сохраните отчёт после девяти заданий. Отдельно отметьте, какие из семи экранов можно использовать как новые эталоны.

[Код](https://github.com/alexeyvozniak/PEtrolab-new/commit/c531cf27b2d95d3764378de8a6858df3a68c1b9d) · [Установка и оба обновления](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52599701038) · [13 сценариев установленной версии](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326) · [Сравнение снимков](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52609268590)

SHA-256 установщика `013d91db47ee520c0e0cd86c35a2b623f8153c932502473059ca670533490130`. MSI без цифровой подписи. Проверки выполнены на тестовых данных. Рабочие книги диска O не использовались.

В первой попытке тест обучения нажал недоступную во время запуска кнопку. Повтор на том же коммите прошёл полностью, включая 375 тестов Python, 94 UI, 41 Tauri и 4 Sites. [Правка ожидания в тесте](https://github.com/alexeyvozniak/PEtrolab-new/pull/152) отдельно. В проекте из 1.0.1 обе пары E01/S01 и E02/S02 появились без повторного импорта.

| Срез | Наблюдения на 1.0.2 | Журнал |
|---|---|---|
| 1. Поставка | Чистая установка, окно, служба и удаление | [build](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52599701038/job/162773389885) |
| 2. Миграции | Обновление с 0.1.6 и пробное обновление. Отдельно проверены номера EPMA и SIMS при переходе с 1.0.1 | [upgrade_points](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072751) |
| 3. Excel и качество | Проверена блокировка формулы в B3. Повторные заголовки Ni с wt.% и ppm сохранены раздельно | [excel](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072673) · [mixed](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072680) |
| 4. Очередь | Проверены откат очереди и сохранённый рецепт | [garnet](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072522) |
| 5. Физические образцы | Сверена группировка образцов | [filters](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072514) |
| 6. Анализы и фильтры | На четырёх листах до и после открытия совпали 120 000 ячеек в 10 000 анализов. Четыре значения ниже предела обнаружения | [large](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072572) · [filters](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072514) |
| 7. Отбор и группы | Проверены состав группы и выбор на разных страницах | [groups](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072667) · [large](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072572) |
| 8. Правки и экспорт | Проверены конфликт при правке Excel, история значений и выгрузка CSV/XLSX | [groups](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072667) · [ternary](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072820) |
| 9. Поиск и обзор | Проверены запросы с изотопами и переход к исходным данным | [routes](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072517) |
| 10. Диаграммы | Тройные координаты, отношения, AFM, APFU пироксена, РЗЭ и мультиэлементные спектры | [ternary](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072820) · [groups](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072667) |
| 11. Видимость | Проверены скрытие и возврат данных | [routes](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072517) |
| 12. Раскладки и экспорт | Проверены поля, повторное открытие и SVG | [screens](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072329) · [routes](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072517) |
| 13. Связи | Проверены связи с публикацией и DOI | [garnet](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072522) |
| 14. Шлифы и фото | Проверен переход от фотографии через аналитическую точку к анализу на диаграмме | [routes](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072517) |
| 15. Научные расчёты | Титанистый гранат с суммарным железом, разделение по Droop на 12 O, сравнение версий оливина. По 9 составам получены 3 уверенных, 5 неуверенных результатов и один случай недостаточных данных. Проверены 4 карточки | [garnet](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072522) · [archive](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072405) · [minerals](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072813) |
| 16. Статистика | Сравнение групп, проверка совместимости данных и кластеризация | [screens](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072329) |
| 17. Публикации | Проверены 7 файлов, 54 исходные ячейки и 96 нормированных точек, встроенный шрифт PDF | [groups](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072667) |
| 18. Рабочие состояния и перенос | Проверены восстановление архива и доступ к проекту без старых путей | [archive](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072405) · [ternary](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072820) |
| 19. Комплексная приёмка | Проверены обучение до SVG, масштаб Windows и ширина WebView 390 px. Ждём независимый отчёт и решение по семи экранам | [routes](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072517) · [dpi](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072696) · [archive](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162793072405) |
| 20. Выпуск Windows | Сформирован комплект проверки. Публикация ожидает приёмки | [kit](https://github.com/alexeyvozniak/PEtrolab-new/actions/runs/52608686326/job/162795066672) |

## Что требует решения

- Независимая проверка на этом MSI по Review.html. При ошибке привязки, повреждении исходника или недоступности основного маршрута выпуск останавливается.
- В Screens.html слева сохранившиеся фрагменты прежних эталонов, справа полные снимки 1.0.2. У длинных идентификаторов в таблице статистики есть переносы. Эталоны не заменялись.
- Перемещение между мониторами с разным масштабом не проверено. Проверка 390 px касается отдельных разделов WebView. В меню сохранилась подпись Desktop v2 alpha. Идентификация доступна при импорте и в карточке анализа. Химия пород остаётся пилотной.
- Перенос личных таблиц с диска O запланирован после выпуска. Сохранить путь, лист, диапазон и контекст каталога. Не выводить из папок фактический состав, метод или форму железа. Проверить дубли и спорные единицы до записи, затем сверить результаты по исходным ячейкам после перезапуска.
