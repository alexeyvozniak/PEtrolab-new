import { useEffect, useRef, useState } from "react";

const MAX_BYTES = 8 * 1024 * 1024;

/** The clipboard is read only from the explicit paste event in this dialog.
 * Keep precisely the text returned by the event, not textarea-normalized text. */
export function ClipboardPasteDialog({ close, submit, pending }) {
  const dialog = useRef(null);
  const [captured, setCaptured] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    const element = dialog.current;
    if (element.showModal) element.showModal();
    else element.open = true;
    return () => element.close?.();
  }, []);
  const paste = event => {
    event.preventDefault();
    if (pending) return;
    const raw = event.clipboardData?.getData("text/plain") || "";
    if (!raw.trim() || new TextEncoder().encode(raw).byteLength > MAX_BYTES || raw.includes("\0")) {
      setCaptured("");
      setError("Скопируйте прямоугольный диапазон Excel с заголовками, не более 8 МБ и 250 000 ячеек.");
      return;
    }
    setError("");
    setCaptured(raw);
  };
  return <dialog ref={dialog} className="import-result-dialog clipboard-import-dialog" aria-label="Вставить таблицу из Excel"
    onKeyDown={event => event.stopPropagation()} onCancel={event => {event.preventDefault(); if (!pending) close();}}>
    <header><div><h2>Вставить таблицу из Excel</h2>
      <p>Выделите прямоугольный диапазон в Excel, включая заголовки, и вставьте его сюда (Ctrl+V).</p></div>
      <button type="button" disabled={pending} aria-label="Закрыть вставку" onClick={close}>×</button></header>
    <p>Будут сохранены только скопированные отображаемые значения. Формулы, адреса в книге, форматирование и сведения об объединённых ячейках недоступны. Пустые ячейки не будут заполнены автоматически. Координаты отсчитываются от вставленного диапазона.</p>
    <textarea autoFocus aria-label="Скопированный диапазон Excel" rows={8} spellCheck={false}
      placeholder="Нажмите Ctrl+V" value={captured} disabled={pending} onPaste={paste}
      onChange={() => {setCaptured("");setError("Вставьте диапазон через Ctrl+V.");}} />
    {error && <p role="alert">{error}</p>}
    {captured && <p role="status">Копия текста получена. Данные не сохранены до проверки полей.</p>}
    <footer><button className="outline-button" type="button" disabled={pending} onClick={close}>Отмена</button>
      <button type="button" className="primary-button" disabled={pending || !captured} onClick={async () => {
        setError("");
        try {await submit(captured);} catch (caught) {setError(caught.message || String(caught));}
      }}>Добавить к проверке</button></footer>
  </dialog>;
}
