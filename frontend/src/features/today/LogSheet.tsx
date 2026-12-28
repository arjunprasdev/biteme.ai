import { english } from "../../i18n/en";
import { DishToken } from "../../design-system/Food";
import { motion } from "framer-motion";
import { useEffect, useState } from "react";
import { Sheet, Stepper, useToast } from "../../components/ui";
import { api } from "../../lib/api";
import { kcal, PROV_LABEL, SLOT_LABEL } from "../../lib/format";
import type { Nutrition, ParsedItem, Slot, Today } from "../../lib/types";

const scale = (n: Nutrition, f: number): Nutrition =>
  Object.fromEntries(
    Object.entries(n).map(([k, v]) => [k, Math.round(v * f * 10) / 10]),
  ) as unknown as Nutrition;

/** Shared editor: free text -> parsed items (servings editable) -> save. Also used by voice log confirm. */
export function ItemsEditor({
  items,
  onChange,
}: {
  items: (ParsedItem & { base: number })[];
  onChange: (i: (ParsedItem & { base: number })[]) => void;
}) {
  return (
    <div className="stack" style={{ gap: 8 }}>
      {items.map((it, i) => (
        <motion.div
          key={i}
          className="pick"
          initial={{ opacity: 0, x: -10 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ delay: i * 0.05 }}
        >
          <DishToken dish={it} />
          <div className="stack" style={{ gap: 2, flex: 1 }}>
            <b>{it.matched_name ?? it.name}</b>
            {it.provenance === "estimate" && it.nutrition.kcal <= 0 ? (
              <span className="muted">{copy.notFoundLoggedWithoutCaloriesTry}</span>
            ) : (
              <span className="muted">
                {it.provenance === "estimate" ? "≈" : ""}
                {kcal(it.nutrition.kcal)}
                {copy.kcalP}
                {Math.round(it.nutrition.protein_g)}
                {copy.g}
                {PROV_LABEL[it.provenance]}
              </span>
            )}
          </div>
          <Stepper
            value={it.servings}
            onChange={(v) =>
              onChange(
                items.map((x, j) =>
                  j === i
                    ? {
                        ...x,
                        servings: v,
                        quantity_g:
                          x.quantity_g === null ? null : Math.round((x.quantity_g * v) / x.servings),
                        nutrition: scale(x.nutrition, v / x.servings),
                      }
                    : x,
                ),
              )
            }
          />
          <button
            aria-label={copy.remove}
            onClick={() => onChange(items.filter((_, j) => j !== i))}
            style={{ color: "var(--muted)" }}
          >
            ✕
          </button>
        </motion.div>
      ))}
    </div>
  );
}

export default function LogSheet({
  open,
  onClose,
  slot: initialSlot,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  slot: Slot;
  onSaved: (t: Today) => void;
}) {
  const [text, setText] = useState("");
  const [slot, setSlot] = useState<Slot>(initialSlot);
  const [items, setItems] = useState<(ParsedItem & { base: number })[]>([]);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  useEffect(() => {
    if (open) {
      setText("");
      setItems([]);
      setSlot(initialSlot);
    }
  }, [open, initialSlot]);

  const parse = async () => {
    if (!text.trim()) return;
    setBusy(true);
    try {
      const r = await api.parseMeal(text);
      setItems(r.items.map((i) => ({ ...i, base: i.servings })));
      if (r.slot) setSlot(r.slot);
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const save = async () => {
    setBusy(true);
    try {
      const r = await api.logMeal({
        slot,
        source: "manual",
        items: items.map((i) => ({
          name: i.matched_name ?? i.name,
          food_id: i.food_id,
          servings: i.servings,
          quantity_g: i.quantity_g,
          nutrition: i.nutrition,
          provenance: i.provenance,
          confidence: i.confidence,
        })),
      });
      toast(copy.mealLogged);
      onSaved(r.today);
      onClose();
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const total = items.reduce((a, i) => a + i.nutrition.kcal, 0);

  return (
    <Sheet open={open} onClose={onClose} label={copy.logAMeal}>
      <div className="stack">
        <h2 style={{ fontSize: 22, fontWeight: 900 }}>{copy.logAMeal}</h2>
        <div className="chips">
          {(Object.keys(SLOT_LABEL) as Slot[]).map((s) => (
            <button key={s} className="chip" aria-pressed={slot === s} onClick={() => setSlot(s)}>
              {SLOT_LABEL[s]}
            </button>
          ))}
        </div>
        <div className="row">
          <input
            className="input"
            placeholder={copy.text2RotiAKatoriOfDal}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && parse()}
          />
          <button className="btn btn-soft" disabled={busy || !text.trim()} onClick={parse}>
            {busy && !items.length ? "…" : copy.add}
          </button>
        </div>
        {items.length > 0 && <ItemsEditor items={items} onChange={setItems} />}
        {items.length > 0 && (
          <button className="btn btn-primary btn-block" disabled={busy} onClick={save}>
            {copy.log}
            {kcal(total)}
            {copy.kcal}
          </button>
        )}
      </div>
    </Sheet>
  );
}

const copy = english.LogSheet;
