import { useJourney } from "../lib/journey";
import { english } from "../i18n/en";
import { useState } from "react";
import { motion } from "framer-motion";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { DishToken, SourceBadge } from "../design-system/Food";
import { Sheet, useToast } from "./ui";
import { api } from "../lib/api";
import type { Envelope, RecoItem } from "../lib/types";
import { kcal } from "../lib/format";

export function RecoCard({ item, onOpen }: { item: RecoItem; onOpen: () => void }) {
  return (
    <motion.article layout className={"reco " + item.tier}>
      <div className="row">
        <motion.div layoutId={"token-" + (item.id ?? item.name)}>
          <DishToken dish={item} />
        </motion.div>
        <div>
          <span className="eyebrow">{item.tier}</span>
          <h4>{item.name}</h4>
          <SourceBadge source={item.provenance} />
        </div>
      </div>
      <p className="sub">{item.reasons[0]}</p>
      <div className="row between">
        <small>
          {kcal(item.nutrition.kcal)}
          {copy.kcal}
          {Math.round(item.nutrition.protein_g)}
          {copy.gProtein}
        </small>
        <button className="text-link" onClick={onOpen}>
          {copy.dishDetails}
        </button>
      </div>
    </motion.article>
  );
}

export default function EnvelopeView({
  env,
  compact = false,
  hideHeadline = false,
  onLogged,
  onChoose,
}: {
  env: Envelope;
  compact?: boolean;
  hideHeadline?: boolean;
  onLogged?: () => void;
  onChoose?: (item: RecoItem) => Promise<void>;
}) {
  const scope = "recommendation." + (env.session_id ?? "home") + ".";
  const [detail, setDetail] = useJourney<RecoItem | null>(scope + "detail", null, true);
  const [compare, setCompare] = useJourney(scope + "compare", false, true);
  const [selection, setSelection] = useJourney<string[]>(scope + "selection", []);
  const [chosen, setChosen] = useJourney(scope + "chosen", "");
  const [busy, setBusy] = useState(false);
  const qc = useQueryClient(),
    toast = useToast();
  const reference = useQuery({
    queryKey: ["reference", detail?.food_id],
    queryFn: () => api.reference(detail!.food_id!),
    enabled: !!detail?.food_id,
    staleTime: Infinity,
  });
  const items = [...env.tiers.best, ...env.tiers.better, ...env.tiers.good];
  async function choose(item: RecoItem) {
    if (!onChoose && (!env.followup || !item.id)) return;
    setBusy(true);
    try {
      if (onChoose) await onChoose(item);
      else await api.choose(env.followup!.reminder_id, item.id!);
      setChosen(item.name);
      setDetail(null, false);
      await qc.invalidateQueries({ queryKey: ["today"] });
      onLogged?.();
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="stack">
      {!compact && (
        <>
          {!hideHeadline && <h2>{env.headline}</h2>}
          <p className="sub">{env.summary}</p>
        </>
      )}
      {chosen && (
        <p role="status" className="insight win">
          {copy.chosen}
          {chosen}
          {copy.nothingLoggedYetConfirmWhatYou}
        </p>
      )}
      {items.length > 1 && (
        <button
          className="btn btn-soft"
          onClick={() => {
            setCompare(true);
            setSelection(items.slice(0, 2).map((i) => i.id ?? i.name));
          }}
        >
          {copy.compareDishes}
        </button>
      )}
      {!items.length && <p>{copy.noSuitableDishesFoundTryAnother}</p>}
      {(compact ? items.slice(0, 1) : items).map((item) => (
        <RecoCard key={item.id ?? item.name} item={item} onOpen={() => setDetail(item)} />
      ))}
      {!!env.excluded.length && (
        <details>
          <summary>
            {copy.notForYou}
            {env.excluded.length})
          </summary>
          {env.excluded.map((x) => (
            <p key={x.name}>
              {x.name} · {x.reason}
            </p>
          ))}
        </details>
      )}
      <Sheet open={!!detail} onClose={() => setDetail(null)} label={copy.dishDetails}>
        {detail && (
          <div className="stack">
            <div className="row">
              <motion.div layoutId={"token-" + (detail.id ?? detail.name)}>
                <DishToken dish={detail} />
              </motion.div>
              <div>
                <span className="eyebrow">
                  {detail.tier}
                  {copy.choice}
                </span>
                <h2>{detail.name}</h2>
              </div>
            </div>
            <p>
              {detail.serving_desc || copy.perServing} · <SourceBadge source={detail.provenance} />
            </p>
            <p>
              {kcal(detail.nutrition.kcal)}
              {copy.kcal}
              {detail.nutrition.protein_g}
              {copy.gProtein2}
              {detail.nutrition.carbs_g}
              {copy.gCarbs}
              {detail.nutrition.fat_g}
              {copy.gFat}
              {detail.nutrition.fibre_g}
              {copy.gFibre}
            </p>
            {detail.provenance === "indb" && detail.matched_name && (
              <p>
                {copy.matchedToIndb}
                {detail.matched_name}
              </p>
            )}
            {reference.data && reference.data.ingredients.length > 0 && (
              <details>
                <summary>Reference ingredients</summary>
                <p>From the matched recipe, not a verified restaurant ingredient list.</p>
                <ul>
                  {reference.data.ingredients.map((line, i) => (
                    <li key={i}>{line.ingredient}</li>
                  ))}
                </ul>
              </details>
            )}
            {reference.isError && (
              <button className="text-link" onClick={() => reference.refetch()}>
                Retry recipe reference
              </button>
            )}
            {detail.price != null && (
              <p>
                {copy.menuPrice}
                {detail.price}
              </p>
            )}
            <h3>{copy.whyThisPick}</h3>
            {detail.reasons.map((r) => (
              <p key={r}>{r}</p>
            ))}
            {detail.tweaks.length > 0 && (
              <details>
                <summary>{copy.customiseMyOrder}</summary>
                {detail.tweaks.map((t) => (
                  <p key={t}>{t}</p>
                ))}
              </details>
            )}
            {(env.followup || onChoose) && (
              <button className="btn btn-primary" disabled={busy} onClick={() => choose(detail)}>
                {copy.iLlHaveThis}
              </button>
            )}
            <button className="btn btn-ghost" onClick={() => setDetail(null)}>
              {copy.close}
            </button>
          </div>
        )}
      </Sheet>
      <Sheet open={compare} onClose={() => setCompare(false)} label={copy.compareDishes}>
        <div className="stack">
          <h2>{copy.compareDishes}</h2>
          <div className="chips">
            {items.map((i) => {
              const id = i.id ?? i.name;
              return (
                <button
                  key={id}
                  className="chip"
                  aria-pressed={selection.includes(id)}
                  disabled={!selection.includes(id) && selection.length >= 3}
                  onClick={() =>
                    setSelection(
                      selection.includes(id) ? selection.filter((v) => v !== id) : [...selection, id],
                    )
                  }
                >
                  {i.name}
                </button>
              );
            })}
          </div>
          <div className="comparison">
            {items
              .filter((i) => selection.includes(i.id ?? i.name))
              .map((i) => (
                <section key={i.name} className="stack">
                  <DishToken dish={i} />
                  <b>{i.name}</b>
                  <SourceBadge source={i.provenance} />
                  <span>{i.serving_desc || copy.perServing}</span>
                  <span>
                    {kcal(i.nutrition.kcal)}
                    {copy.kcal2}
                  </span>
                  <span>
                    {i.nutrition.protein_g}
                    {copy.gProtein}
                  </span>
                  <p className="sub">{i.reasons[0]}</p>
                </section>
              ))}
          </div>
          <button className="btn btn-soft" onClick={() => setCompare(false)}>
            {copy.done}
          </button>
        </div>
      </Sheet>
      {env.disclaimers.map((d) => (
        <small className="muted" key={d}>
          {d}
        </small>
      ))}
    </div>
  );
}

const copy = english.Envelope;
