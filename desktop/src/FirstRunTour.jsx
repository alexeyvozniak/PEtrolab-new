import { useEffect, useId, useRef } from "react";
import "./firstRunTour.css";
import { TOUR_CHAPTERS } from "./firstRunTourContent";

const examples = __PETROLAB_TOUR_EXAMPLES__;

export function moveTourAfter(index, completed, destination) {
  return completed.includes(TOUR_CHAPTERS[0].steps[index]?.id)
    ? TOUR_CHAPTERS[0].steps.findIndex((step) => step.id === destination) : index;
}

function focusTarget(root, id, screen) {
  const candidates = root?.querySelectorAll(`[data-tour-target~="${id}"]`) ?? [];
  const target = Array.from(candidates).find((element) => !element.disabled && element.getAttribute("aria-disabled") !== "true")
    ?? Array.from(root?.querySelectorAll("[data-tour-screen]") ?? []).find((item) => item.dataset.tourScreen === screen && !item.disabled);
  if (!target) return;
  target.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  target.focus({ preventScroll: true });
}

export function FirstRunTour({ chapter, index, screen, blocked, desktopAvailable, onChapter, onChange, onNavigate, onClose, onDownload }) {
  const box = useRef(null);
  const next = useRef(null);
  const showButton = useRef(null);
  useEffect(() => { showButton.current?.focus(); }, []);
  const titleId = useId();
  const { steps } = TOUR_CHAPTERS[chapter];
  const step = steps[index];
  const last = index === steps.length - 1;
  const example = examples[step.id];

  function show() {
    if (screen === step.screen) {
      focusTarget(box.current?.closest(".app-shell"), step.target ?? step.id, step.screen);
    } else {
      onNavigate(step.screen);
      // React commits the workspace change before the browser paints the next frame.
      requestAnimationFrame(() => focusTarget(box.current?.closest(".app-shell"), step.target ?? step.id, step.screen));
    }
  }

  return <section className="first-run-tour" ref={box} aria-label="Тур по PetroLab"
    onKeyDown={(event) => {
      if (event.key === "Escape") { event.stopPropagation(); onClose(); }
    }}>
    <div className="first-run-tour-chapters">
      <label>Раздел тура
        <select value={chapter} onChange={(event) => onChapter(Number(event.target.value))}>
          {TOUR_CHAPTERS.map(({title}, i) => <option value={i} key={title}>{title}</option>)}
        </select>
      </label>
      {chapter !== 0 && <label>Шаг тура
        <select value={index} onChange={(event) => onChange(Number(event.target.value))}>
          {steps.map(({ id, title }, i) => <option value={i} key={id}>{i + 1}. {title}</option>)}
        </select>
      </label>}
    </div>
    <div className="first-run-tour-copy" aria-live="polite" aria-atomic="true">
      <small>Тур по PetroLab · {index + 1} из {steps.length}</small>
      <h3 id={titleId}>{step.title}</h3>
      <p>{step.text}</p>
      {example && (desktopAvailable
        ? <button className="first-run-tour-example" type="button" onClick={() => onDownload(example.name)}>{example.label}</button>
        : <a className="first-run-tour-example" href={example.href} download={example.name}>{example.label}</a>)}
      {step.id === "plot-spectra" && <small>Источник данных по гранатам: Diella et al., Minerals 9, 728, табл. 6; DOI 10.3390/min9120728; лицензия CC BY 4.0. В CSV собраны средние значения по образцам.</small>}
      {!desktopAvailable && step.screen === "Импорт" && <small>Импорт можно попробовать в установленном PetroLab Desktop.</small>}
    </div>
    <div className="first-run-tour-actions" aria-describedby={titleId}>
      <button ref={showButton} className="outline-button" type="button" onClick={show} disabled={blocked}
        aria-label={`Показать шаг: ${step.title}`}>Показать</button>
      <button className="outline-button" type="button" onClick={() => {
        onChange(index - 1);
        if (index === 1) next.current?.focus();
      }} disabled={index === 0}>Назад</button>
      <button ref={next} className="primary-button" type="button" onClick={last ? onClose : () => onChange(index + 1)}>
        {last ? "Завершить" : "Далее"}
      </button>
      <button className="outline-button first-run-tour-close" type="button" onClick={onClose} aria-label="Закрыть тур">×</button>
    </div>
    {step.tips?.length > 0 && <details key={step.id} className="first-run-tour-tips">
      <summary>Тонкости шага</summary>
      <ul>{step.tips.map((tip) => <li key={tip}>{tip}</li>)}</ul>
    </details>}
  </section>;
}
