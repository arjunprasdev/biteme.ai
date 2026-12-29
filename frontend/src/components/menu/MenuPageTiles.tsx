import type { ChangeEvent } from "react";
import type { PageTile } from "../../lib/runtime/menuView";
import "./menu.css";

const LABEL: Record<PageTile["state"], string> = {
  uploading: "Uploading",
  waiting: "Queued",
  reading: "Reading",
  done: "Read",
  failed: "Couldn't read",
  not_menu: "Not a menu",
};

/** One tile per page; state comes only from real events (or local upload/retry state). Failed pages offer retry. */
export default function MenuPageTiles({
  tiles, thumbs, busy, onRetry, onRetake,
}: {
  tiles: PageTile[];
  thumbs: readonly (string | null)[];
  busy: boolean;
  onRetry: (page_no: number) => void;
  onRetake: (page_no: number, file: File) => void;
}) {
  return (
    <ol className="mn-tiles" aria-label="Menu pages">
      {tiles.map((t) => {
        const thumb = thumbs[t.page_no - 1] ?? null;
        const bad = t.state === "failed" || t.state === "not_menu";
        return (
          <li key={t.page_no} className={`mn-tile mn-${t.state}`}>
            {thumb ? <img src={thumb} alt="" className="mn-thumb" /> : <span className="mn-thumb mn-thumb-empty" aria-hidden="true">{t.page_no}</span>}
            <span className="mn-tile-label" aria-live="polite">Page {t.page_no} · {LABEL[t.state]}</span>
            {bad && t.error && <span className="mn-tile-error">{t.error}</span>}
            {bad && (
              <span className="mn-tile-actions">
                {thumb && (
                  <button type="button" className="btn" disabled={busy} onClick={() => onRetry(t.page_no)}>Retry</button>
                )}
                <label className="btn mn-file">
                  {thumb ? "New photo" : "Pick photo to retry"}
                  <input
                    type="file"
                    accept="image/jpeg,image/png,image/webp"
                    capture="environment"
                    disabled={busy}
                    onChange={(e: ChangeEvent<HTMLInputElement>) => {
                      const f = e.target.files?.[0];
                      e.target.value = "";
                      if (f) onRetake(t.page_no, f);
                    }}
                  />
                </label>
              </span>
            )}
          </li>
        );
      })}
    </ol>
  );
}
