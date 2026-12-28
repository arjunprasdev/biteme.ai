import { useJourney } from "../../lib/journey";
import { english } from "../../i18n/en";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { DishToken } from "../../design-system/Food";
import { Sheet, Stepper, useToast } from "../../components/ui";
import { api } from "../../lib/api";
import { kcal, PROV_LABEL } from "../../lib/format";
import type { Nutrition, ParsedItem, Today } from "../../lib/types";
import { ItemsEditor, portion } from "./LogSheet";

const scale = (n: Nutrition, f: number): Nutrition =>
  Object.fromEntries(
    Object.entries(n).map(([k, v]) => [k, Math.round(v * f * 10) / 10]),
  ) as unknown as Nutrition;

/** "What did you end up eating?" — answer the 2-hour follow-up in one or two taps. */
export default function FollowupSheet({
  id,
  onClose,
  onSaved,
}: {
  id: string | null;
  onClose: () => void;
  onSaved: (t?: Today) => void;
}) {
  const q = useQuery({ queryKey: ["reminder", id], queryFn: () => api.reminder(id!), enabled: !!id });
  const [picked, setPicked] = useJourney<Record<string, number>>(
    "picked:" + id,
    q.data?.chosen_id ? { [q.data.chosen_id]: 1 } : {},
  );
  const [other, setOther] = useJourney("other", "");
  const [extra, setExtra] = useJourney<(ParsedItem & { base: number })[]>("extra:" + id, []);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const d = q.data;

  const parseOther = async () => {
    if (!other.trim()) return;
    setBusy(true);
    try {
      const r = await api.parseMeal(other);
      setExtra((x) => [...x, ...r.items.map((i) => ({ ...i, base: i.servings }))]);
      setOther("");
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const submit = async () => {
    if (!d) return;
    const items = [
      ...d.choices
        .filter((c) => picked[c.id])
        .map((c) => ({
          name: c.name,
          food_id: c.food_id,
          reco_item_id: c.id,
          servings: picked[c.id],
          quantity_g: c.serving_g ? Number((c.serving_g * picked[c.id]).toFixed(1)) : null,
          nutrition: scale(c.nutrition, picked[c.id]),
          provenance: c.provenance,
          confidence: c.confidence,
        })),
      ...extra.map((i) => ({
        name: i.matched_name ?? i.name,
        food_id: i.food_id,
        servings: i.servings,
        quantity_g: i.quantity_g,
        nutrition: i.nutrition,
        provenance: i.provenance,
        confidence: i.confidence,
      })),
    ];
    setBusy(true);
    try {
      const r = await api.answerReminder(d.id, {
        slot: d.slot ?? "dinner",
        location: d.reco_kind === "restaurant" ? "restaurant" : "home",
        items,
      });
      toast(copy.mealConfirmedYourNextPicksWill);
      onSaved(r.today);
      onClose();
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const dismiss = async (skipped: boolean) => {
    if (!d) return;
    try {
      await api.dismissReminder(d.id, skipped);
      onSaved();
      onClose();
    } catch (e) {
      toast((e as Error).message);
    }
  };
  const total =
    (d?.choices ?? []).reduce((a, c) => a + (picked[c.id] ? c.nutrition.kcal * picked[c.id] : 0), 0) +
    extra.reduce((a, i) => a + i.nutrition.kcal, 0);
  const any = Object.keys(picked).length + extra.length > 0;

  return (
    <Sheet open={!!id} onClose={onClose} label={copy.mealFollowUp}>
      {q.isError ? (
        <button onClick={() => q.refetch()}>{copy.retryMealFollowUp}</button>
      ) : !d ? (
        <div className="shimmer" style={{ height: 220 }} />
      ) : !d.answerable ? (
        <div className="stack">
          <h2>{copy.alreadyAnswered}</h2>
          <button className="btn btn-soft" onClick={onClose}>
            {copy.close}
          </button>
        </div>
      ) : (
        <div className="stack">
          <h2 style={{ fontSize: 22, fontWeight: 900 }}>{d.title}</h2>
          <p className="sub">
            {copy.tapWhatYouHadFrom}
            {d.reco_kind === "restaurant" ? copy.theMenu : copy.yourIdeas}
            {copy.adjustPortionsIfYouShared}
          </p>
          <div className="stack" style={{ gap: 8 }}>
            {d.choices.map((c) => (
              <div
                key={c.id}
                className="pick"
                aria-pressed={!!picked[c.id]}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) {
                    e.preventDefault();
                    e.currentTarget.click();
                  }
                }}
                onClick={() =>
                  setPicked((p) => {
                    const n = { ...p };
                    if (n[c.id]) delete n[c.id];
                    else n[c.id] = 1;
                    return n;
                  })
                }
              >
                <DishToken dish={c} />
                <span className="check">{picked[c.id] ? "✓" : ""}</span>
                <span className="stack" style={{ gap: 2, flex: 1 }}>
                  <b>{c.name}</b>
                  <span className="muted">
                    {portion(
                      picked[c.id] ?? 1,
                      c.serving_desc,
                      c.serving_g ? c.serving_g * (picked[c.id] ?? 1) : null,
                    )}{" "}
                    · {kcal(c.nutrition.kcal * (picked[c.id] ?? 1))}
                    {copy.kcal}
                    {PROV_LABEL[c.provenance]}
                  </span>
                </span>
                {!!picked[c.id] && (
                  <span onClick={(e) => e.stopPropagation()}>
                    <Stepper value={picked[c.id]} onChange={(v) => setPicked((p) => ({ ...p, [c.id]: v }))} />
                  </span>
                )}
              </div>
            ))}
          </div>
          <div className="row">
            <input
              className="input"
              placeholder={copy.somethingElseEG1Masala}
              value={other}
              onChange={(e) => setOther(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && parseOther()}
            />
            <button className="btn btn-soft" disabled={busy || !other.trim()} onClick={parseOther}>
              {copy.add}
            </button>
          </div>
          {extra.length > 0 && <ItemsEditor items={extra} onChange={setExtra} />}
          <button className="btn btn-primary btn-block" disabled={!any || busy} onClick={submit}>
            {any ? `Confirm what I ate · ${kcal(total)} kcal` : copy.pickWhatYouAte}
          </button>
          <div className="row between">
            <button className="btn btn-ghost" onClick={() => dismiss(true)}>
              {copy.iSkippedThisMeal}
            </button>
            <button className="btn btn-ghost" onClick={onClose}>
              {copy.notNow}
            </button>
          </div>
        </div>
      )}
    </Sheet>
  );
}

const copy = english.FollowupSheet;
