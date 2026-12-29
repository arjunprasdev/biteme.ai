import type { CardData } from "../../lib/voice/protocol";

const isObj = (x: unknown): x is Record<string, unknown> => !!x && typeof x === "object" && !Array.isArray(x);
const num = (x: unknown) => (typeof x === "number" && Number.isFinite(x) ? Math.round(x) : null);
const PROV: Record<string, string> = { declared: "On the menu", indb: "INDB", usda: "USDA FDC", web_published: "Published",
  derived: "Computed recipe", demo: "Sample data", estimate: "Estimate", user: "You entered" };

/** kcal with its provenance and sources — numbers never appear without where they came from. */
function Kcal({ n }: { n: unknown }) {
  if (!isObj(n)) return null;
  const k = num(n.kcal);
  if (k === null) return null;
  const sources = Array.isArray(n.sources) ? n.sources.filter(isObj).map((s) => String(s.title ?? s.attribution ?? "")).filter(Boolean) : [];
  const p = typeof n.provenance === "string" ? n.provenance : "";
  return (
    <span className="vl-kcal">
      {k} kcal{n.status === "provisional" ? " (provisional)" : ""}
      <span className="vl-prov">{PROV[p] ?? p}{sources.length ? ` · ${sources.slice(0, 2).join(", ")}` : ""}</span>
    </span>
  );
}

/** Compact cards shown beside speech. reco items carry data-voice-target / data-voice-rank for ui.highlight. */
export default function VoiceCards({ cards }: { cards: { card: CardData; provisional: boolean }[] }) {
  return (
    <div className="vl-cards">
      {cards.map(({ card: c, provisional }, i) => {
        if (c.card === "reco_list" && Array.isArray(c.items)) {
          return (
            <section key={i} className="vl-card" aria-label={String(c.headline ?? "Suggestions")}>
              {typeof c.headline === "string" && <strong>{c.headline}</strong>}
              <ol className="vl-reco">
                {c.items.filter(isObj).map((it, j) => (
                  <li key={String(it.reco_item_id ?? j)} data-voice-target={typeof it.reco_item_id === "string" ? it.reco_item_id : undefined}
                    data-voice-rank={typeof it.rank === "number" ? it.rank : j + 1}>
                    <span className="vl-rank">{typeof it.rank === "number" ? it.rank : j + 1}</span>
                    <span className="vl-title">{String(it.title ?? "")}{it.is_anchor === true ? " · your pick" : ""}</span>
                    {typeof it.tier === "string" && <span className={`vl-tier vl-${it.tier}`}>{it.tier}</span>}
                    <Kcal n={it.nutrition} />
                  </li>
                ))}
              </ol>
            </section>
          );
        }
        if (c.card === "reco_item") {
          return (
            <section key={i} className={`vl-card${provisional ? " vl-provisional" : ""}`} data-voice-target={typeof c.reco_item_id === "string" ? c.reco_item_id : undefined}>
              <strong>{String(c.title ?? "")}</strong> <Kcal n={c.nutrition} />
            </section>
          );
        }
        if (c.card === "log_draft" && Array.isArray(c.items)) {
          return (
            <section key={i} className="vl-card" aria-label="Draft (not logged yet)">
              <strong>Draft — not logged yet</strong>
              <ul>{c.items.filter(isObj).map((it, j) => (
                <li key={j}>{String(it.name ?? "")}{typeof it.quantity_g === "number" ? ` · ${Math.round(it.quantity_g)} g` : ""} <Kcal n={it.nutrition} /></li>
              ))}</ul>
            </section>
          );
        }
        if (c.card === "day_summary" && isObj(c.totals)) {
          const left = isObj(c.remaining) ? num(c.remaining.kcal) : null;
          return (
            <section key={i} className="vl-card">
              <strong>{String(c.local_date ?? "Today")}</strong>
              <span>{num(c.totals.kcal) ?? 0} kcal logged{left !== null ? ` · ${Math.max(0, left)} left` : ""}</span>
            </section>
          );
        }
        if (c.card === "source_chip") {
          return <span key={i} className="vl-chip">{String(c.label ?? PROV[String(c.provenance)] ?? "")}</span>;
        }
        if (c.card === "followup") {
          return <section key={i} className="vl-card">{String(c.prompt ?? "")}</section>;
        }
        if (c.card === "menu_items_review") {
          return <section key={i} className="vl-card">Menu read — open Eat Out to check the dishes.</section>;
        }
        return null;
      })}
    </div>
  );
}
