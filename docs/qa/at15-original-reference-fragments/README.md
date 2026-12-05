# AT-15. Уцелевшие строки утверждённых эталонов

Во всех семи PNG первые пять блоков данных `IDAT` проходят проверку CRC. Следующий блок повреждён. Из проверенных блоков извлечены полные строки исходного изображения. Фрагменты сохранены отдельно с исходной шириной, без масштабирования и дорисовки. Утверждённые файлы в `docs/design/reference/screens` сохранены побайтово. Копии из архивного снимка проекта содержат то же повреждение. [Контрольные суммы](original-fragments.json).

| Экран | Уцелело строк | Снимок приложения |
| --- | ---: | --- |
| [Слои и поля](plotting-layers-fields-approved-v1-fragment.png) | 326 из 1058 | [AT-28 · счётчик полей](../at28-plot-export-field-count/msi/AT-28-fields-included-1440.png) |
| [Выбор задачи](statistics-task-approved-v1-fragment.png) | 305 из 1058 | [AT-15 · статистика](../screenshots/at15-secondary-native-viewports/AT-15-1440x900-statistics-task.png) |
| [Проверка данных](statistics-data-review-approved-v1-fragment.png) | 253 из 1058 | [AT-12 · состав признаков и групп](../at12-native-group-comparison/AT-12-comparison-input.png) |
| [Проверка доменов](statistics-data-review-domain-guard-approved-v1-fragment.png) | 287 из 1059 | [AT-30 · разные домены](../screenshots/at30-native-statistics/AT-30-mixed-domain-review.png) |
| [Выбор метода](statistics-guided-method-approved-v1-fragment.png) | 349 из 1058 | [AT-12 · метод и предпросмотр](../at12-method-distribution-preview/msi/AT-12-method-preview-1440.png) |
| [Сравнение групп](statistics-comparison-result-approved-v1-fragment.png) | 293 из 1058 | [AT-12 · результат на 1.0.0](../at14-main-100-combined/AT-12-comparison-result.png) |
| [Кластеры](statistics-clustering-result-approved-v1-fragment.png) | 344 из 1058 | [AT-29 · кластеризация](../screenshots/at29-native-work-groups/AT-29-robust-result.png) |

По верхним полосам сверены заголовки, начало рабочих областей, место счётчика полей и три области выбора статистического метода.

## Уцелевшие нижние строки

Последовательные блоки `IDAT` в хвосте исходных файлов проходят проверку CRC после сдвига на одну шестнадцатеричную цифру. Для каждого сохранённого фрагмента декодирование достигает конца потока с правильными границами строк. Два запуска с разным заполнением предшествующего словаря дают одинаковые сохранённые байты. Фрагмент начинается со строки, которая восстанавливается независимо от предыдущих пикселей. Строки не масштабированы. [Контрольные суммы и координаты](bottom-fragments.json)

| Экран | Строки исходного PNG, включая границы |
| --- | ---: |
| [Слои и поля](plotting-layers-fields-approved-v1-bottom-fragment.png) | 981–1058 |
| [Проверка данных](statistics-data-review-approved-v1-bottom-fragment.png) | 935–1058 |
| [Результат сравнения групп](statistics-comparison-result-approved-v1-bottom-fragment.png) | 977–1058 |

Нижняя полоса эталона результата содержит команду копирования ссылки на расчёт. В действующем приложении результат открывается из истории. Формат такой ссылки и сценарий открытия по ней пока не описаны в текстовом контракте экрана. Между верхними и нижними полосами остаётся утраченная область. Для приёмки всей страницы требуются полные оригиналы или утверждение замен.
