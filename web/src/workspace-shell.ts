// Compact CAD workspace. Native controls retain keyboard and focus behaviour.
import brandUrl from '../../src/uvyazka/ui/uvyazka.svg';

const paths:Record<string,string>={
 cube:'<path d="m12 3 9 5v8l-9 5-9-5V8zM3 8l9 5 9-5M12 13v8"/>',
 layers:'<path d="m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5"/>',
 open:'<path d="M3 7V5h6l2 2h10v13H3zM3 11h18"/>',
 sliders:'<path d="M4 7h16M4 17h16M8 4v6M16 14v6"/>',
 close:'<path d="m6 6 12 12M18 6 6 18"/>',
 fit:'<path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5"/>',
 ruler:'<path d="m3 16 13-13 5 5L8 21zM7 12l2 2M10 9l2 2M13 6l2 2"/>',
 cut:'<path d="M4 4h16v16H4zM2 15 22 9"/>',
 info:'<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7v1"/>',
 list:'<path d="M9 5h12M9 12h12M9 19h12M3 5h1M3 12h1M3 19h1"/>',
 top:'<path d="M4 4h16v16H4zM4 10h16M10 4v16"/>',
 play:'<path d="m9 5 11 7-11 7z"/>',
 search:'<circle cx="10" cy="10" r="6"/><path d="m15 15 6 6"/>'
};
export const icon=(name:string)=>`<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${paths[name]||paths.cube}</svg>`;
export const workspaceShell=`
<header class="app-header">
 <div class="project-bar">
  <a class="project-bar-brand" id="memory-link" href="/" aria-label="Увязка — обзор проекта"><img class="project-bar-mark" src="${brandUrl}" alt="Увязка" width="110" height="30"></a>
  <div class="project-bar-context"><span class="project-bar-name" id="viewer-project-name">Проект</span></div>
  <nav class="project-bar-nav" aria-label="Представления проекта"><a id="back" data-project-exit href="/#documents">Документы</a><a id="viewer-model-register" data-project-exit href="/?register=bim-models#registers">Реестр моделей</a><span id="mode-view" class="project-bar-current" aria-current="page">3D-вьювер</span><button type="button" id="mode-simulate" hidden>Сценарий</button></nav>
 </div>
 <div class="viewer-toolbar">
  <div class="file-heading"><h1 id="file-title">Загрузка модели…</h1><span id="geometry-kind"></span></div>
  <div class="header-actions"><a id="measurement-link" href="/measurements/" hidden>Лист и измерения ↗</a><button id="open-workspace" title="Сохранить сцену, скачать проект или экспортировать IFC">Сохранение и экспорт</button><button id="theme-toggle" title="Переключить тему">Тёмная тема</button><button id="replace-model" title="Открыть файл вместо всех моделей текущей сцены. Добавить к сцене — соседняя кнопка.">Открыть файл</button><button id="open-file" class="add-model-primary" aria-label="Добавить модель" title="Добавить RVT, IFC, NWD или NWC к сцене">${icon('open')}<span>Добавить модель</span></button></div>
 </div>
</header>
<main>
 <nav class="tool-rail" aria-label="Инструменты модели">
  <button id="toggle-tree" aria-label="Структура модели" aria-expanded="true" aria-controls="model-panel">${icon('layers')}<span>Модель</span></button>
  <button id="iso" title="Аксонометрия">${icon('cube')}<span>3D</span></button>
  <button id="top" title="Вид сверху">${icon('top')}<span>План</span></button>
  <button id="cut" aria-pressed="false" aria-label="Разрез модели">${icon('cut')}<span>Разрез</span></button>
  <button id="measure" aria-pressed="false" aria-label="Измерить расстояние">${icon('ruler')}<span>Замер</span></button>
  <button id="toggle-inspector" aria-label="Свойства модели" aria-expanded="true" aria-controls="properties-panel">${icon('list')}<span>Свойства</span></button>
  <button id="open-network" aria-label="Инженерные связи">${icon('layers')}<span>Связи</span></button><div class="rail-spacer"></div>
  <button id="file-settings" aria-label="Модель и параметры расчёта" title="Модель и параметры расчёта">${icon('sliders')}<span>Параметры</span></button>
  <button id="help" aria-label="Справка" title="Справка">${icon('info')}<span>Справка</span></button>
 </nav>
 <div class="workarea">
  <div class="error" id="error" role="alert" hidden></div>
  <div class="workspace">
   <aside class="model-tree" id="model-panel">
    <div class="panel-head"><h2>Дерево модели</h2><button id="close-tree" class="icon-button" aria-label="Скрыть структуру">${icon('close')}</button></div>
    <div id="scene-members"></div><div class="tree-tools"><label class="search-field">${icon('search')}<input id="element-search" aria-label="Найти элемент или документ модели" type="search" placeholder="Элемент, вид, лист: имя, ID…" title="Название, семейство, тип, Revit ID, IFC ID или GlobalId"></label><details class="compact-filters"><summary>Фильтры и параметры</summary><details id="parameter-search-details" class="parameter-search"><summary>Поиск по параметрам</summary><label>Параметр<input id="parameter-name" list="parameter-names" placeholder="Например, FireRating или Мощность" autocomplete="off"></label><datalist id="parameter-names"></datalist><div class="parameter-condition"><select id="parameter-operator" aria-label="Условие параметра"><option value="contains">Содержит</option><option value="equals">Равно</option><option value="exists">Заполнен</option><option value="missing">Не заполнен / отсутствует</option><option value="gt">Больше</option><option value="gte">Не меньше</option><option value="lt">Меньше</option><option value="lte">Не больше</option></select><input id="parameter-value" aria-label="Значение параметра" placeholder="Значение"></div><small>Числа — в единицах источника, без пересчёта.</small><button id="add-parameter">Добавить условие</button><select id="parameter-combine" aria-label="Объединение условий"><option value="all">Все условия (И)</option><option value="any">Любое условие (ИЛИ)</option></select><div id="parameter-active"></div><button id="clear-parameter">Сбросить параметры</button></details><details id="level-filter" class="facet-filter"></details><details id="category-filter" class="facet-filter"></details><label class="storey-picker">Система<select id="system-filter"><option value="">Все системы</option></select></label><label class="system-only-toggle"><input id="visibility-filter" type="checkbox" checked><span>Применять фильтры к 3D</span></label><div id="system-summary" aria-live="polite"></div></details><label class="storey-picker">Дерево<select id="tree-grouping"><option value="categories">По категориям</option><option value="levels">По уровням</option></select></label><div class="selection-toolbar"><span id="selection-count">Выбрано 0</span><button id="undo-visibility" disabled title="Отменить последнее изменение видимости">↶ Видимость</button></div></div>
    <div class="visibility-recovery" aria-label="Восстановление скрытых элементов"><span id="hidden-count" role="status">Скрыто: 0</span><button id="browse-hidden" aria-label="Список скрытых элементов" aria-pressed="false" disabled>Список</button><button id="restore-hidden" title="Вернуть скрытые элементы, сохранив поиск и положение камеры" disabled>Вернуть все</button></div><p id="hidden-list-note" hidden>Скрытые элементы · поиск и фильтры временно не применяются к списку. Отметьте элемент, чтобы вернуть его в 3D.</p>
    <div class="tree-match-actions" aria-label="Действия с результатами поиска"><button id="hide-matches" disabled>Скрыть найденные</button><button id="show-matches" disabled>Показать</button><button id="isolate-matches" disabled>Только найденные</button></div><div id="element-tree"></div><button id="reset-visibility" class="reset-tree">${icon('fit')}Показать всю модель</button>
   </aside>
   <section class="scene" aria-label="Рабочая область модели">
    <div id="canvas"></div><div id="cad-host" hidden></div><div id="no-model"><strong>Добавьте модель проекта</strong><p>RVT / IFC — модель, системы и свойства; NWD / NWC — геометрия.<br>DWG / DXF — просмотр чертежа.</p><button id="empty-add-model" class="add-model-primary">${icon('open')}Добавить модель</button><small>Файл обрабатывается на вашем устройстве</small></div>
    <div class="scene-tools"><button id="fit" title="Вписать модель · F" aria-label="Вписать модель">${icon('fit')}</button><button id="xray" aria-pressed="false" title="Прозрачная модель" aria-label="Прозрачная модель">${icon('layers')}</button></div>
    <div id="cut-controls" hidden><label>Ось сечения<select id="cut-axis" aria-label="Ось сечения"><option>Z</option><option>X</option><option>Y</option></select><output id="cut-height"></output><input id="cut-position" type="range" min="0" max="100" value="50" aria-label="Положение сечения"></label><label class="check"><input id="cut-reverse" type="checkbox">Обратная сторона</label><button id="cut-box">Область выбранного элемента</button></div><div id="measure-controls" hidden></div>
    <div class="scene-caption simulation-only"><span>Последовательность строительства</span><strong id="active-stage">Сценарий не выбран</strong></div>
    <div class="canvas-hint">Мышь — вращение <span>Правая кнопка — перемещение</span> · F — вписать</div>
   </section>
   <aside class="properties-panel" id="properties-panel"><div class="panel-head"><h2 id="inspector-title">Свойства модели</h2><button id="close-inspector" class="icon-button" aria-label="Скрыть свойства">${icon('close')}</button></div><div id="selected-visibility-actions" class="selected-visibility-actions" hidden><button id="hide-selected">Скрыть</button><button id="show-selected">Показать</button><button id="isolate-selected">Только выбранные</button></div><div class="inspector-tabs" role="group" aria-label="Содержимое инспектора"><button id="properties-tab" aria-pressed="true">Свойства</button><button id="network-tab" aria-pressed="false">Связи</button></div><div class="properties-scroll"><div id="property-content"><div class="inspector" id="inspector"></div><div class="inspector" id="resources"></div></div><div class="inspector" id="engineering-panel" hidden></div></div></aside>
  </div>
  <section class="simulation-dock simulation-only" aria-label="Управление симуляцией">
   <div class="playback">
    <span class="dock-label">4D<span>Ход строительства</span></span>
    <button id="calculate-current" class="primary" hidden>Рассчитать график</button><button id="play" aria-label="Воспроизвести" class="primary" disabled>▶</button><button id="rewind" aria-label="В начало" disabled>↶</button>
    <select id="rate" aria-label="Скорость"><option value="1">1×</option><option value="10">10×</option><option value="60" selected>60×</option><option value="240">240×</option></select>
    <select id="scenes" aria-label="Сцена работ"><option value="">Выберите этап</option></select>
    <span id="clock">0 мин</span><input id="time" type="range" min="0" max="1" value="0" aria-label="Виртуальное время" disabled>
    <details class="view-options"><summary title="Отображение и обход модели">${icon('sliders')}</summary><div><button id="tour" aria-pressed="false">Автопоказ</button><button id="worker-route">Путь бригады</button><label class="check"><input id="site" type="checkbox" checked>Площадка</label><label class="check"><input id="show-complete" type="checkbox" checked>Будущие элементы</label></div></details>
    <select id="time-unit" aria-label="Единицы шкалы"><option value="days">Сутки</option><option value="hours">Часы</option><option value="minutes">Минуты</option></select>
    <select id="timeline-zoom" aria-label="Масштаб графика"><option value="1">1:1</option><option value="2">2×</option><option value="4">4×</option></select>
    <button id="toggle-schedule" aria-label="Показать график" aria-expanded="true" aria-controls="schedule-panel">${icon('list')}</button>
   </div>
   <section class="schedule-panel" id="schedule-panel">
    <div class="gantt-scroll"><div id="gantt" aria-label="Расчётный график работ"><div id="gantt-ruler"></div><div id="gantt-body"></div></div></div>
    <div class="export-actions"><span id="schedule-summary">Нет выбранного расчёта</span><a id="csv" hidden>CSV</a><a id="journal" hidden>JSON</a><button id="schedule-details-toggle" aria-expanded="false" aria-controls="schedule-details">Основания и длительности</button></div>
    <div id="schedule-details" hidden><div class="metrics" id="metrics"></div><div class="schedule-wrap"><table><thead><tr><th>Работа</th><th>Начало / конец, мин</th><th>Ход работ</th><th>Основание</th></tr></thead><tbody id="schedule"></tbody></table></div></div>
   </section>
  </section>
 </div>
</main>
<footer class="status-bar"><span class="status-indicator" aria-hidden="true"></span><span id="workspace-status" role="status">Загрузка</span><button id="status-details">Подробности</button><span class="privacy-label">Обработка на устройстве</span><span class="formats">DWG / RVT / IFC / NWD / NWC</span></footer>
<dialog id="file-dialog" aria-labelledby="file-dialog-title"><div class="panel-head"><h2 id="file-dialog-title">Файл и параметры</h2><button id="close-file" class="icon-button" aria-label="Закрыть параметры">${icon('close')}</button></div><div class="dialog-content"><button id="workspace-settings">Сохранение сцены и экспорт</button><label>Проект<select id="projects" aria-label="Проект"></select></label><label hidden>Сохранённый сценарий<select id="runs" aria-label="Рассчитанный сценарий"></select></label><label>Сохранённая модель<select id="models" aria-label="Пространственная модель"></select></label><div id="import-host"></div><details class="notes simulation-only"><summary>Допущения и покрытие</summary><div id="assumptions">Нет выбранного расчёта.</div></details></div></dialog>
<dialog id="help-dialog" aria-labelledby="help-title"><div class="panel-head"><h2 id="help-title">Работа с моделью</h2><button id="close-help" class="icon-button" aria-label="Закрыть справку">${icon('close')}</button></div><div class="dialog-content"><p>Откройте DWG, DXF, RVT, IFC, NWD или NWC. Выберите элемент на модели или в структуре — его свойства появятся справа.</p><dl><dt>Вращение</dt><dd>Левая кнопка мыши</dd><dt>Перемещение</dt><dd>Правая кнопка или стрелки</dd><dt>Масштаб</dt><dd>Колесо мыши</dd><dt>Вписать модель</dt><dd>F при фокусе на холсте</dd><dt>Дерево и видимость</dt><dd>Модель → категория → элементы; переключатель «По уровням» добавляет уровень перед категорией. RVT использует категории Revit, IFC — классы IFC, DWG/DXF — слои. Галочка показывает или скрывает ветку, «Только» оставляет её в сцене. Скрытые элементы остаются в дереве. «Показать всю модель» сбрасывает скрытие и фильтры.</dd><dt>Поиск</dt><dd>Строка поиска ищет элементы по названию, семейству, типу, Revit ID, IFC ID и GlobalId, а документы — по имени и Revit ID. Под RVT-моделью доступны листы, виды, спецификации и размещения; выбор открывает исходную запись. #123 — точный IFC ID; revit:123 — точный Revit ID. В «Поиск по параметрам» добавляйте условия и объединяйте их через «И» или «ИЛИ». Уровни и категории можно выбирать по несколько. Галочка «Применять фильтры к 3D» управляет видимостью результатов; без неё фильтруется только дерево. Если «Показать» возвращает выбранный элемент вне текущей выборки, эта галочка отключается, а условия поиска сохраняются. «Только найденные» изолирует результаты в 3D.</dd><dt>Снять выделение</dt><dd>Escape при фокусе на холсте</dd></dl><div class="notice">RVT читается частично. DWG и DXF открываются как чертежи.</div></div></dialog>`;
