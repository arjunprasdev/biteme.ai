import { PROV_LABEL } from "../lib/format";
import type { Nutrition, Provenance } from "../lib/types";

export function DishToken({ dish }: { dish: { name: string; nutrition?: Partial<Nutrition> } }) {
  const n = dish.nutrition;
  const grams = [n?.protein_g, n?.carbs_g, n?.fat_g, n?.fibre_g].map((v) => Math.max(0, v || 0));
  const total = grams.reduce((a, b) => a + b, 0);
  let offset = 0;
  return (
    <svg className="dish-token" role="img" aria-label={dish.name} viewBox="0 0 80 80">
      <circle cx="40" cy="40" r="38" fill="var(--ivory)" />
      <circle cx="40" cy="40" r="32" fill="none" stroke="var(--line)" strokeWidth="5" />
      {grams.map((v, i) => {
        const start = offset;
        offset += total ? (100 * v) / total : 0;
        return (
          v > 0 && (
            <circle
              key={i}
              cx="40"
              cy="40"
              r="32"
              fill="none"
              stroke={["var(--forest)", "var(--sage)", "var(--apricot)", "var(--better)"][i]}
              strokeWidth="5"
              pathLength="100"
              strokeDasharray={`${offset - start} ${100 - offset + start}`}
              strokeDashoffset={-start}
              transform="rotate(-90 40 40)"
            />
          )
        );
      })}
      <text x="40" y="49" textAnchor="middle" fill="var(--forest)" fontSize="26" fontFamily="Georgia">
        {dish.name
          .trim()
          .split(/\s+/)
          .slice(0, 2)
          .map((s) => Array.from(s)[0])
          .join("")
          .toLocaleUpperCase()}
      </text>
    </svg>
  );
}
export function SourceBadge({ source }: { source: Provenance }) {
  return <span className={"source " + source}>{PROV_LABEL[source] ?? "Source unavailable"}</span>;
}
export type SceneName =
  "welcome" | "table" | "kitchen" | "garden" | "lounge" | "thinking" | "empty" | "error" | "offline";
export function Scene({ name }: { name: SceneName }) {
  if (name === "welcome" || name === "kitchen" || name === "table") {
    const path = "/illustrations/" + (name === "kitchen" ? "welcome" : name);
    return (
      <img
        className="scene scene-render"
        alt=""
        width="360"
        height="260"
        loading={name === "welcome" ? "eager" : "lazy"}
        src={path + "-1x.webp"}
        srcSet={`${path}-1x.webp 1x, ${path}-2x.webp 2x, ${path}-3x.webp 3x`}
      />
    );
  }
  return (
    <img
      className="scene"
      src={`/illustrations/${name}.svg`}
      width="360"
      height="260"
      loading="lazy"
      alt=""
    />
  );
}
