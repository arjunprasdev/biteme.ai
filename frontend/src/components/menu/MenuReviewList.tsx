import { useState, type ChangeEvent, type FocusEvent, type KeyboardEvent } from "react";
import {
  editableFields, editItem, fieldValue, isLowConfidence, NUMERIC_FIELDS, VEG_FLAGS, type MenuItemReview,
} from "../../lib/runtime/menuView";
import "./menu.css";

const FIELD_LABEL: Record<string, string> = {
  name: "Name", section: "Section", price: "Price", declared_kcal: "kcal on menu", veg_flag: "Veg", description: "Description",
};
const label = (f: string) => FIELD_LABEL[f] ?? f.replace(/_/g, " ");

/**
 * Extracted items grouped by page. Low-confidence fields are highlighted and open an editor in one tap.
 * Read-only while pages are still being read (items stream in as each page finishes).
 */
export default function MenuReviewList({
  items, editable, onChange,
}: {
  items: readonly MenuItemReview[];
  editable: boolean;
  onChange: (next: MenuItemReview[]) => void;
}) {
  const [open, setOpen] = useState<string | null>(null); // `${index}:${field}`
  const flagged = items.reduce((n, i) => n + (i.low_confidence_fields?.length ? 1 : 0), 0);
  const pages = Array.from(new Set(items.map((i) => i.page_no))).sort((a, b) => a - b);

  const update = (idx: number, field: string, raw: string) =>
    onChange(items.map((it, i) => (i === idx ? editItem(it, field, raw) : it)));
  const remove = (idx: number) => onChange(items.filter((_, i) => i !== idx));
  const add = (page_no: number) => {
    onChange([...items, { page_no, name: "", menu_item_id: null, low_confidence_fields: ["name"] }]);
    setOpen(`${items.length}:name`);
  };

  if (items.length === 0) return <p className="muted">No dishes found yet.</p>;

  return (
    <section className="mn-review" aria-label="Dishes found">
      {editable && flagged > 0 && (
        <p className="insight" role="status">{flagged} {flagged === 1 ? "dish needs" : "dishes need"} a quick check — tap a highlighted field to fix it.</p>
      )}
      {pages.map((p) => (
        <div key={p} className="mn-page">
          <h3 className="mn-page-title">Page {p}</h3>
          <ul className="mn-items">
            {items.map((it, idx) => it.page_no !== p ? null : (
              <li key={`${idx}-${it.menu_item_id ?? "new"}`} className="mn-item">
                {editableFields(it).map((f) => {
                  const id = `${idx}:${f}`;
                  const low = isLowConfidence(it, f);
                  const value = fieldValue(it, f);
                  if (editable && open === id) {
                    const commit = (raw: string) => { update(idx, f, raw); setOpen(null); };
                    return f === "veg_flag" ? (
                      <select key={f} className="input mn-edit" aria-label={label(f)} autoFocus defaultValue={value || "unknown"}
                        onChange={(e: ChangeEvent<HTMLSelectElement>) => commit(e.target.value)} onBlur={() => setOpen(null)}>
                        {VEG_FLAGS.map((v) => <option key={v} value={v}>{v}</option>)}
                      </select>
                    ) : (
                      <input key={f} className="input mn-edit" aria-label={label(f)} autoFocus defaultValue={value}
                        inputMode={NUMERIC_FIELDS.has(f) ? "decimal" : "text"}
                        onBlur={(e: FocusEvent<HTMLInputElement>) => commit(e.currentTarget.value)}
                        onKeyDown={(e: KeyboardEvent<HTMLInputElement>) => {
                          if (e.key === "Enter") commit(e.currentTarget.value);
                          if (e.key === "Escape") setOpen(null);
                        }} />
                    );
                  }
                  const text = value || (f === "name" ? "Unnamed dish" : "—");
                  return editable ? (
                    <button key={f} type="button" className={`mn-field${f === "name" ? " mn-name" : ""}${low ? " mn-low" : ""}`}
                      aria-label={`${label(f)}: ${text}${low ? " (please check)" : ""}. Tap to edit`} onClick={() => setOpen(id)}>
                      {f !== "name" && <span className="mn-field-label">{label(f)}</span>}{text}
                    </button>
                  ) : (
                    <span key={f} className={`mn-field${f === "name" ? " mn-name" : ""}${low ? " mn-low" : ""}`}>
                      {f !== "name" && <span className="mn-field-label">{label(f)}</span>}{text}
                    </span>
                  );
                })}
                {editable && <button type="button" className="mn-remove" aria-label={`Remove ${it.name || "dish"}`} onClick={() => remove(idx)}>×</button>}
              </li>
            ))}
          </ul>
          {editable && <button type="button" className="btn mn-add" onClick={() => add(p)}>Add a dish on page {p}</button>}
        </div>
      ))}
    </section>
  );
}
