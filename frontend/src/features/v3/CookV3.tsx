import { useState, type ChangeEvent, type FormEvent } from "react";
import RecoResults from "../../components/reco/RecoResults";
import { RecoSkeleton } from "../../components/reco/RecoSkeleton";
import { RuntimeError } from "../../lib/runtime/client";
import type { Slot } from "../../lib/runtime/contracts";
import { normalizeRecoList } from "../../lib/runtime/recoView";
import { newIdempotencyKey, useAction } from "../../lib/runtime/useAction";

interface RecommendResult {
  card?: unknown;
  context?: Record<string, unknown>;
  anchor_status?: string;
}

const SLOTS: Slot[] = ["breakfast", "lunch", "snack", "dinner"];

/** Cook: recommend_meals {context: "home", slot, anchor?}. A named dish stays item #1 (server-ordered). */
export default function CookV3() {
  const [slot, setSlot] = useState<Slot>("dinner");
  const [anchor, setAnchor] = useState("");
  const reco = useAction<RecommendResult>("recommend_meals", { invalidate: [] });
  const result = reco.data?.result;
  const list = normalizeRecoList(result?.card, "home");

  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const dish = anchor.trim();
    reco.mutate({ key: newIdempotencyKey("recommend_meals"), args: { context: "home", slot, ...(dish ? { anchor: dish } : {}) } });
  };

  const err = reco.error;
  const errText = err instanceof RuntimeError && err.code === "rate_limited"
    ? `Too many requests — try again in ${err.retryAfterSeconds ?? 60} s.`
    : err?.message;

  return (
    <section className="rc-list" aria-label="Cook at home">
      <form className="rc-form" onSubmit={submit}>
        <label>
          <span>Meal</span>
          <select className="input" value={slot} onChange={(e: ChangeEvent<HTMLSelectElement>) => setSlot(e.target.value as Slot)}>
            {SLOTS.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
        <label>
          <span>A dish you want (optional)</span>
          <input
            className="input"
            value={anchor}
            maxLength={80}
            placeholder="e.g. rajma chawal"
            onChange={(e: ChangeEvent<HTMLInputElement>) => setAnchor(e.target.value)}
          />
        </label>
        <button type="submit" className="btn btn-primary" disabled={reco.isPending}>Suggest meals</button>
      </form>
      {reco.isPending && <RecoSkeleton label="Finding meal combos" />}
      {errText && !reco.isPending && <p role="alert">{errText}</p>}
      {!reco.isPending && result?.anchor_status === "excluded" && (
        <p className="insight" role="status">That dish doesn't fit your diet or allergies, so similar options come first.</p>
      )}
      {!reco.isPending && list && <RecoResults list={list} context={result?.context} />}
    </section>
  );
}
