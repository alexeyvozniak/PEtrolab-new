# AT-15. Уцелевшие строки утверждённых эталонов

Во всех семи PNG первые пять блоков данных `IDAT` проходят проверку CRC. Следующий блок повреждён. Из проверенных блоков извлечены полные строки исходного изображения. Фрагменты сохранены отдельно с исходной шириной, без масштабирования и дорисовки. Утверждённые файлы в `docs/design/reference/screens` сохранены побайтово. Копии из архивного снимка проекта содержат то же повреждение. [Контрольные суммы](original-fragments.json).

| Экран | Уцелело строк | Снимок приложения |
| --- | ---: | --- |
| [Слои и поля](plotting-layers-fields-approved-v1-fragment.png) | 326 из 1058 | [AT-28 · контур KDE](../screenshots/at28-native-kde/AT-28-kde-settings.png) |
| [Выбор задачи](statistics-task-approved-v1-fragment.png) | 305 из 1058 | [AT-15 · статистика](../screenshots/at15-secondary-native-viewports/AT-15-1440x900-statistics-task.png) |
| [Проверка данных](statistics-data-review-approved-v1-fragment.png) | 253 из 1058 | [AT-12 · состав признаков и групп](../at12-native-group-comparison/AT-12-comparison-input.png) |
| [Проверка доменов](statistics-data-review-domain-guard-approved-v1-fragment.png) | 287 из 1059 | [AT-30 · разные домены](../screenshots/at30-native-statistics/AT-30-mixed-domain-review.png) |
| [Выбор метода](statistics-guided-method-approved-v1-fragment.png) | 349 из 1058 | [AT-12 · метод сравнения](../at12-native-group-comparison/AT-12-comparison-method.png) |
| [Сравнение групп](statistics-comparison-result-approved-v1-fragment.png) | 293 из 1058 | [AT-12 · результат на 1.0.0](../at14-main-100-combined/AT-12-comparison-result.png) |
| [Кластеры](statistics-clustering-result-approved-v1-fragment.png) | 344 из 1058 | [AT-29 · кластеризация](../screenshots/at29-native-work-groups/AT-29-robust-result.png) |

Уцелевших строк хватает для сверки заголовков, навигации и начала рабочих областей. Например, на утверждённом экране выбора метода видны три области, включая предпросмотр распределения справа. В снимке приложения правая область занята условиями расчёта. Для приёмки всей страницы требуются полные оригиналы или отдельное утверждение замен.
