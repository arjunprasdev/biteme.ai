import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import MenuPageTiles from "../../components/menu/MenuPageTiles";
import MenuReviewList from "../../components/menu/MenuReviewList";
import RecoResults from "../../components/reco/RecoResults";
import { RecoSkeleton } from "../../components/reco/RecoSkeleton";
import { RuntimeError, requestJson } from "../../lib/runtime/client";
import type { RecoListCard, Slot } from "../../lib/runtime/contracts";
import { clearMenuSession, loadMenuSession, saveMenuSession, type MenuSession } from "../../lib/runtime/menuSession";
import { checkImage, currentUserId, MAX_MENU_PAGES, uploadMenuPage } from "../../lib/runtime/menuUpload";
import {
  applyRetries, latestReviewCard, menuStepCopy, mergePageItems, pageTiles, reviewPhase, verifiableItems,
  type MenuItemReview, type TileState,
} from "../../lib/runtime/menuView";
import { currentStep, normalizeRecoList } from "../../lib/runtime/recoView";
import { executeAction, newIdempotencyKey } from "../../lib/runtime/useAction";
import { useTaskStream } from "../../lib/runtime/useTaskStream";

const SLOTS: Slot[] = ["breakfast", "lunch", "snack", "dinner"];
const guessSlot = (): Slot => {
  const h = new Date().getHours();
  return h < 11 ? "breakfast" : h < 16 ? "lunch" : h < 18 ? "snack" : "dinner";
};
interface StartResult { task_id: string; scan_id: string; status?: string; events_url?: string }
interface RecommendResult { card?: unknown; context?: Record<string, unknown>; anchor_status?: string | null }

const message = (e: unknown): string => {
  if (e instanceof RuntimeError) {
    if (e.code === "forbidden_path") return "The upload location was rejected. Please sign in again and retry.";
    if (e.code === "not_waiting_for_review") return "This scan has already moved on — refreshing.";
    if (e.code === "rate_limited") return `Too many requests — try again in ${e.retryAfterSeconds ?? 60} s.`;
  }
  return e instanceof Error ? e.message : "Something went wrong.";
};
const cancelTask = (id: string) => requestJson(`/tasks/${id}/cancel`, { method: "POST" }).catch(() => undefined);

/**
 * Eat Out (F4): photos → private storage → start_menu_review → per-page tiles from task events → review with
 * one-tap fixes (autosaved via verify_menu {draft:true} + IndexedDB) → verify_menu → ranked combos.
 */
export default function MenuScanV3() {
  const [owner, setOwner] = useState<string | null>(null);
  const [session, setSession] = useState<MenuSession | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [files, setFiles] = useState<File[]>([]);
  const [thumbs, setThumbs] = useState<string[]>([]);
  const [restaurant, setRestaurant] = useState("");
  const [slot, setSlot] = useState<Slot>(guessSlot);
  const [uploading, setUploading] = useState<Record<number, { state: TileState; error?: string | null }> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [reco, setReco] = useState<{ list: RecoListCard; context?: unknown; anchorStatus?: string | null } | null>(null);
  const [recoBusy, setRecoBusy] = useState(false);
  const [anchor, setAnchor] = useState("");
  const asked = useRef<string | null>(null);

  const patch = (p: Partial<MenuSession>) => setSession((s) => {
    if (!s) return s;
    const n = { ...s, ...p };
    void saveMenuSession(n);
    return n;
  });

  useEffect(() => {
    currentUserId()
      .then(async (id) => { setOwner(id); setSession(await loadMenuSession(id)); })
      .catch((e: unknown) => setError(message(e)))
      .finally(() => setLoaded(true));
  }, []);

  useEffect(() => {
    const urls = files.map((f) => URL.createObjectURL(f));
    setThumbs(urls);
    return () => urls.forEach((u) => URL.revokeObjectURL(u));
  }, [files]);

  const main = useTaskStream(session?.taskId ?? null);
  const sub = useTaskStream(session?.retry?.taskId ?? null);
  const card = latestReviewCard(main.events);
  const phase = reviewPhase(main.events);
  const items: MenuItemReview[] = session?.items ?? applyRetries(card?.items ?? [], session?.retryItems ?? {});
  const waiting = phase === "waiting" && !session?.retry;
  const tiles = session
    ? pageTiles(session.pageCount, main.events, card, session.local)
    : pageTiles(files.length, [], null, uploading ?? {});

  // Retried pages that finished before review: seed the editable list so the draft save includes them.
  useEffect(() => {
    if (phase === "waiting" && session && !session.items && card && Object.keys(session.retryItems).length > 0) {
      patch({ items: applyRetries(card.items, session.retryItems), dirty: true });
    }
  }, [phase, card?.items.length, session?.items]);

  // Autosave edits to the server draft (survives reload on any device) once the task is waiting for review.
  useEffect(() => {
    if (!session?.dirty || !session.items || phase !== "waiting") return;
    const sent = session.items;
    const t = setTimeout(() => {
      setSaving(true);
      executeAction("verify_menu", { args: { scan_id: session.scanId, items: verifiableItems(sent), draft: true } })
        .then(() => setSession((s) => {
          if (!s || s.items !== sent) return s;
          const n = { ...s, dirty: false };
          void saveMenuSession(n);
          return n;
        }))
        .catch((e: unknown) => setError(message(e)))
        .finally(() => setSaving(false));
    }, 1500);
    return () => clearTimeout(t);
  }, [session?.items, session?.dirty, session?.scanId, phase]);

  // A page retry is its own one-page menu_review; when it parks for review, merge its items into that page.
  useEffect(() => {
    const r = session?.retry;
    if (!r) return;
    const p = reviewPhase(sub.events);
    if (p === "failed") {
      patch({ retry: null, local: { ...session.local, [r.page_no]: { state: "failed", error: "Retry failed — try a clearer photo." } } });
      return;
    }
    if (p !== "waiting" && p !== "finished") return;
    const c = latestReviewCard(sub.events);
    const status = c?.pages[0]?.status;
    if (c && status === "done") {
      const local = { ...session.local, [r.page_no]: { state: "done" as TileState } };
      patch(session.items
        ? { retry: null, items: mergePageItems(session.items, r.page_no, c.items), dirty: true, local }
        : { retry: null, retryItems: { ...session.retryItems, [r.page_no]: c.items }, local });
    } else {
      const err = c?.pages[0]?.error ?? (status === "not_menu" ? "This photo doesn't look like a menu." : "Still couldn't read this page.");
      patch({ retry: null, local: { ...session.local, [r.page_no]: { state: status === "not_menu" ? "not_menu" : "failed", error: err } } });
    }
    void cancelTask(r.taskId);
  }, [sub.events]);

  // Ranked combos: a reco_list card from the task if one was emitted, else recommend_meals on the finished scan.
  useEffect(() => {
    if (!session || phase !== "finished" || reco || asked.current === session.taskId) return;
    for (let i = main.events.length - 1; i >= 0; i--) {
      const c = main.events[i].data.card;
      if (main.events[i].type === "card" && c && typeof c === "object" && (c as { card?: unknown }).card === "reco_list") {
        const list = normalizeRecoList(c, "restaurant");
        if (list) { setReco({ list, context: { slot: session.slot } }); return; }
      }
    }
    asked.current = session.taskId;
    void rank();
  }, [phase, main.events.length, session?.taskId]);

  async function rank(dish?: string) {
    if (!session) return;
    setRecoBusy(true);
    setError(null);
    try {
      const res = await executeAction<RecommendResult>("recommend_meals", {
        args: { context: "restaurant", slot: session.slot, constraints: { scan_id: session.scanId }, ...(dish ? { anchor: dish } : {}) },
      });
      const list = normalizeRecoList(res.result.card, "restaurant");
      if (list) setReco({ list, context: res.result.context ?? { slot: session.slot }, anchorStatus: res.result.anchor_status });
      else setError("No combos came back for this menu.");
    } catch (e) {
      setError(message(e));
    } finally {
      setRecoBusy(false);
    }
  }

  function addFiles(list: FileList | null) {
    if (!list) return;
    const picked = Array.from(list);
    const bad = picked.map(checkImage).find((m) => m !== null);
    const ok = picked.filter((f) => checkImage(f) === null);
    const room = MAX_MENU_PAGES - files.length;
    setError(bad ?? (ok.length > room ? `Up to ${MAX_MENU_PAGES} pages per scan.` : null));
    setFiles([...files, ...ok.slice(0, Math.max(0, room))]);
  }

  async function start(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!owner || files.length === 0) return;
    setError(null);
    const key = newIdempotencyKey("scan");
    const state: Record<number, { state: TileState; error?: string | null }> = {};
    files.forEach((_, i) => { state[i + 1] = { state: "uploading" }; });
    setUploading({ ...state });
    const paths: string[] = [];
    try {
      for (let i = 0; i < files.length; i++) {
        try {
          paths.push(await uploadMenuPage(owner, key, `p${i + 1}`, files[i]));
          state[i + 1] = { state: "waiting" };
        } catch (err) {
          state[i + 1] = { state: "failed", error: message(err) };
          throw err;
        } finally {
          setUploading({ ...state });
        }
      }
      const res = await executeAction<StartResult>("start_menu_review", {
        key,
        args: { images: paths, slot, ...(restaurant.trim() ? { restaurant_name: restaurant.trim().slice(0, 120) } : {}) },
      });
      const s: MenuSession = {
        v: 1, owner, key, taskId: res.result.task_id, scanId: res.result.scan_id, pageCount: files.length,
        restaurant: restaurant.trim(), slot, items: null, dirty: false, local: {}, retry: null, retryItems: {}, updatedAt: Date.now(),
      };
      await saveMenuSession(s);
      setSession(s);
      setUploading(null);
    } catch (err) {
      setError(message(err));
    }
  }

  async function retryPage(page_no: number, replacement?: File) {
    if (!session || !owner) return;
    const file = replacement ?? files[page_no - 1];
    if (!file) return;
    if (replacement) {
      const next = [...files];
      next[page_no - 1] = replacement;
      setFiles(next);
    }
    setError(null);
    patch({ local: { ...session.local, [page_no]: { state: "uploading" } } });
    try {
      const path = await uploadMenuPage(owner, session.key, `p${page_no}-retry-${Date.now()}`, file);
      const res = await executeAction<StartResult>("start_menu_review", {
        key: newIdempotencyKey("scan_retry"),
        args: { images: [path], slot: session.slot, ...(session.restaurant ? { restaurant_name: session.restaurant } : {}) },
      });
      patch({ retry: { page_no, taskId: res.result.task_id }, local: { ...session.local, [page_no]: { state: "reading" } } });
    } catch (err) {
      patch({ local: { ...session.local, [page_no]: { state: "failed", error: message(err) } } });
    }
  }

  async function finish() {
    if (!session) return;
    const list = verifiableItems(items);
    if (list.length === 0) { setError("Add at least one dish first."); return; }
    setSubmitting(true);
    setError(null);
    try {
      await executeAction("verify_menu", { args: { scan_id: session.scanId, items: list, draft: false } });
      patch({ items: list, dirty: false });
    } catch (err) {
      setError(message(err));
    } finally {
      setSubmitting(false);
      main.reconnect();
    }
  }

  async function startOver() {
    if (session && (phase === "waiting" || phase === "reading")) void cancelTask(session.taskId);
    if (session?.retry) void cancelTask(session.retry.taskId);
    await clearMenuSession();
    asked.current = null;
    setSession(null); setFiles([]); setReco(null); setUploading(null); setError(null); setAnchor("");
  }

  if (!loaded) return <span className="rc-status" role="status">Loading…</span>;

  if (!session) {
    return (
      <form className="card rc-list" aria-label="Scan a menu" onSubmit={start}>
        <h2>Scan a menu</h2>
        <p className="muted">Add a photo of each menu page (up to {MAX_MENU_PAGES}).</p>
        {files.length > 0 && (
          uploading ? <MenuPageTiles tiles={tiles} thumbs={thumbs} busy onRetry={() => undefined} onRetake={() => undefined} /> : (
            <ul className="mn-picked">
              {thumbs.map((u, i) => (
                <li key={u}>
                  <img src={u} alt={`Page ${i + 1}`} />
                  <button type="button" className="btn" aria-label={`Remove page ${i + 1}`} onClick={() => setFiles(files.filter((_, j) => j !== i))}>×</button>
                </li>
              ))}
            </ul>
          )
        )}
        <div className="mn-bar">
          <label className="btn mn-file">Take photo
            <input type="file" accept="image/jpeg,image/png,image/webp" capture="environment" disabled={!!uploading || files.length >= MAX_MENU_PAGES}
              onChange={(e: ChangeEvent<HTMLInputElement>) => { addFiles(e.target.files); e.target.value = ""; }} />
          </label>
          <label className="btn mn-file">Choose photos
            <input type="file" accept="image/jpeg,image/png,image/webp" multiple disabled={!!uploading || files.length >= MAX_MENU_PAGES}
              onChange={(e: ChangeEvent<HTMLInputElement>) => { addFiles(e.target.files); e.target.value = ""; }} />
          </label>
        </div>
        <label><span>Restaurant (optional)</span>
          <input className="input" value={restaurant} maxLength={120} onChange={(e: ChangeEvent<HTMLInputElement>) => setRestaurant(e.target.value)} />
        </label>
        <label><span>Meal</span>
          <select className="input" value={slot} onChange={(e: ChangeEvent<HTMLSelectElement>) => setSlot(e.target.value as Slot)}>
            {SLOTS.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
        <button type="submit" className="btn btn-primary" disabled={!owner || files.length === 0 || (!!uploading && !error)}>
          {uploading && !error ? "Uploading…" : "Read this menu"}
        </button>
        {error && <p role="alert">{error}</p>}
      </form>
    );
  }

  const step = currentStep(main.events);
  const ranking = phase === "resumed" || (phase === "finished" && !reco) || recoBusy;

  return (
    <section className="card rc-list" aria-label="Menu scan">
      <div className="mn-bar">
        <h2>{session.restaurant || "Your menu"}</h2>
        <button type="button" className="btn" onClick={() => void startOver()}>New scan</button>
      </div>
      <MenuPageTiles tiles={tiles} thumbs={thumbs} busy={!!session.retry || (phase !== "waiting" && phase !== "reading")}
        onRetry={(p) => void retryPage(p)} onRetake={(p, f) => void retryPage(p, f)} />
      {phase === "reading" && step && <span className="mn-status" role="status">{menuStepCopy(step)}</span>}
      {main.state === "error" && (
        <div className="rc-row" role="status">
          <span>{main.error ?? "Lost the connection."}</span>
          <button type="button" className="btn" onClick={main.reconnect}>Reconnect</button>
        </div>
      )}

      {(phase === "reading" || phase === "waiting") && (
        <>
          {phase === "reading" && items.length > 0 && <span className="mn-status">Dishes appear as each page is read.</span>}
          <MenuReviewList items={items} editable={waiting} onChange={(next) => patch({ items: next, dirty: true })} />
          {phase === "waiting" && (
            <div className="mn-bar">
              <button type="button" className="btn btn-primary" disabled={!waiting || submitting || items.length === 0} onClick={() => void finish()}>
                {submitting ? "Sending…" : "Show my combos"}
              </button>
              <span className="mn-status" role="status">
                {session.retry ? "Re-reading a page…" : saving ? "Saving…" : session.dirty ? "Edits kept on this device" : session.items ? "Edits saved" : ""}
              </span>
            </div>
          )}
        </>
      )}

      {phase === "failed" && <p role="alert">This scan couldn't be finished. Start a new scan to try again.</p>}
      {ranking && <RecoSkeleton label={phase === "resumed" && step ? menuStepCopy(step) : "Ranking combos for your goal"} />}
      {reco && !recoBusy && (
        <>
          <form className="rc-form" onSubmit={(e: FormEvent<HTMLFormElement>) => { e.preventDefault(); void rank(anchor.trim() || undefined); }}>
            <label><span>A dish you want (optional)</span>
              <input className="input" value={anchor} maxLength={80} placeholder="e.g. masala dosa" onChange={(e: ChangeEvent<HTMLInputElement>) => setAnchor(e.target.value)} />
            </label>
            <button type="submit" className="btn">Re-rank</button>
          </form>
          {reco.anchorStatus === "not_on_menu" && <p className="insight" role="status">That dish isn't on this menu, so the best fits come first.</p>}
          {reco.anchorStatus === "excluded" && <p className="insight" role="status">That dish doesn't fit your diet or allergies, so similar options come first.</p>}
          <RecoResults list={reco.list} context={reco.context} />
        </>
      )}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
