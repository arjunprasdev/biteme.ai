import { savePage, readPage } from "../../lib/menuPages";
import { useJourney } from "../../lib/journey";
import { english } from "../../i18n/en";
import { useEffect, useRef, useState } from "react";
import { Camera, ImagePlus, TextCursorInput, ArrowUp, Trash2 } from "lucide-react";
import { Scene } from "../../design-system/Food";
import { api } from "../../lib/api";
import { prepareImage } from "../../lib/image";
import EnvelopeView from "../../components/Envelope";
import type { Envelope, MenuLine } from "../../lib/types";

export default function ScanPage() {
  const [pages, setPages] = useJourney<string[]>("pages", []);
  const [urls, setUrls] = useState<Record<string, string>>({});
  const pageKey = JSON.stringify([...pages].sort());
  const [text, setText] = useJourney("text", ""),
    [typing, setTyping] = useJourney("typing", false, true);
  const [restaurant, setRestaurant] = useJourney("restaurant", ""),
    [lines, setLines] = useJourney<MenuLine[] | null>("lines", null),
    [result, setResult] = useJourney<Envelope | null>("result", null, true);
  const [guide, setGuide] = useJourney("guide", false, true);
  const [busy, setBusy] = useState(""),
    [error, setError] = useState("");
  const camera = useRef<HTMLInputElement>(null),
    upload = useRef<HTMLInputElement>(null);
  useEffect(() => {
    let active = true;
    const created: string[] = [];
    const ids: string[] = JSON.parse(pageKey);
    Promise.all(
      ids.map(async (id) => {
        const blob = await readPage(id);
        if (!active) return [id, ""];
        const url = URL.createObjectURL(blob);
        created.push(url);
        return [id, url];
      }),
    )
      .then((entries) => {
        if (active) setUrls(Object.fromEntries(entries));
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
      created.forEach((url) => URL.revokeObjectURL(url));
    };
  }, [pageKey]);
  // Clear a legacy review draft so returning to this page follows the direct curation flow.
  useEffect(() => {
    setLines(null, true);
  }, []);
  async function add(list: File[]) {
    setBusy("Preparing pages");
    setError("");
    try {
      const prepared: typeof pages = [];
      for (const file of list.slice(0, 5 - pages.length)) {
        prepared.push(await savePage(await prepareImage(file)));
      }
      setPages((p) => [...p, ...prepared].slice(0, 5));
      setGuide(false, false);
    } catch {
      setError("That photo could not be opened. Try another image or type the menu.");
    } finally {
      setBusy("");
    }
  }
  async function submit() {
    setBusy(lines ? "Matching dishes and personalising your picks" : "Reading the menu");
    setError("");
    try {
      if (lines) {
        setResult(await api.rankMenu(lines, restaurant));
      } else {
        const review = await api.review(await Promise.all(pages.map(readPage)), text);
        // The editable review screen remains below as a legacy fallback, but new reviews curate directly.
        setResult(await api.rankMenu(review.items, restaurant));
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy("");
    }
  }
  return (
    <main className="stack">
      <div className="row between">
        <span className="eyebrow">{copy.eatOut}</span>
        {/* Legacy shortcut retained for reference; Eat Out no longer shows the Cook at home link here. */}
        {/* <Link className="text-link" to="/cook">{copy.cookAtHome}</Link> */}
      </div>
      <h1 className="page-title">
        {result ? copy.yourMenuPicks : lines ? copy.checkTheMenu : copy.atTheTable}
      </h1>
      {error && <p role="alert">{error}</p>}
      {busy ? (
        <div role="status" className="stack">
          <Scene name="thinking" />
          <h2>{busy}…</h2>
          <div className="shimmer" style={{ height: 64 }} />
        </div>
      ) : result ? (
        <>
          <EnvelopeView env={result} hideHeadline />
          <button className="btn btn-soft" onClick={() => setResult(null)}>
            {copy.backToMenu}
          </button>
        </>
      ) : lines ? (
        <>
          <p className="sub">{copy.correctADishNameOrRemove}</p>
          {lines.map((line, i) => (
            <div key={i} className="field">
              <label htmlFor={"line" + i}>
                {line.matched ? copy.dish : copy.checkThisDish} {i + 1}
              </label>
              <div className="row">
                <input
                  id={"line" + i}
                  className="input"
                  value={line.name}
                  onChange={(e) =>
                    setLines(lines.map((x, j) => (i === j ? { name: e.target.value, price: x.price } : x)))
                  }
                />
                <button
                  aria-label={"Remove dish " + (i + 1)}
                  onClick={() => setLines(lines.filter((_, j) => j !== i))}
                >
                  <Trash2 />
                </button>
              </div>
            </div>
          ))}
          <button
            className="btn btn-primary"
            disabled={!lines.length || lines.some((l) => !l.name.trim())}
            onClick={submit}
          >
            {copy.findMyPicks}
          </button>
          <button className="btn btn-ghost" onClick={() => setLines(null, true)}>
            {copy.backToCapture}
          </button>
        </>
      ) : (
        <>
          <section className="living-hero">
            <Scene name="table" />
            <h2>{copy.whatLooksGoodHere}</h2>
            <p className="sub">{copy.frameOneFullMenuPageAt}</p>
          </section>
          <div className="grid2">
            <button
              className="btn btn-primary"
              disabled={pages.length === 5}
              onClick={() => setGuide(!guide)}
            >
              <Camera size={18} />
              {copy.scanMenu}
            </button>
            <button
              className="btn btn-soft"
              disabled={pages.length === 5}
              onClick={() => upload.current?.click()}
            >
              <ImagePlus size={18} />
              {copy.uploadPhoto}
            </button>
          </div>
          {guide && (
            <section className="capture-guide stack">
              <div aria-hidden className="frame-guide" />
              <p>{copy.keepAllFourCornersInView}</p>
              <button className="btn btn-primary" onClick={() => camera.current?.click()}>
                {copy.openCamera}
              </button>
              <button className="text-link" onClick={() => setGuide(false)}>
                {copy.cancel}
              </button>
            </section>
          )}
          <input
            ref={camera}
            type="file"
            accept="image/*"
            capture="environment"
            hidden
            onChange={(e) => {
              void add(Array.from(e.target.files ?? []));
              e.target.value = "";
            }}
          />
          <input
            ref={upload}
            type="file"
            accept="image/*"
            multiple
            hidden
            onChange={(e) => {
              void add(Array.from(e.target.files ?? []));
              e.target.value = "";
            }}
          />
          {pages.length > 0 && (
            <>
              <b>
                {pages.length}
                {copy.text5Pages}
              </b>
              {pages.map((p, i) => (
                <div className="row" key={p}>
                  <img src={urls[p]} width="52" height="64" alt={`Menu page ${i + 1}`} />
                  <span>
                    {copy.page}
                    {i + 1}
                  </span>
                  <button
                    disabled={!i}
                    aria-label={copy.movePageEarlier}
                    onClick={() => {
                      const next = [...pages];
                      [next[i - 1], next[i]] = [next[i], next[i - 1]];
                      setPages(next);
                    }}
                  >
                    <ArrowUp />
                  </button>
                  <button
                    aria-label={copy.removePage}
                    onClick={() => {
                      setPages(pages.filter((x) => x !== p));
                    }}
                  >
                    <Trash2 />
                  </button>
                </div>
              ))}
            </>
          )}
          <label className="field">
            {copy.restaurantOptional}
            <input className="input" value={restaurant} onChange={(e) => setRestaurant(e.target.value)} />
          </label>
          <button className="btn btn-ghost" onClick={() => setTyping(!typing)}>
            <TextCursorInput size={18} />
            {copy.typeMenu}
          </button>
          {typing && (
            <label className="field">
              {copy.menuText}
              <textarea
                className="input"
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder={copy.oneDishPerLine}
              />
            </label>
          )}
          <button className="btn btn-primary" disabled={!pages.length && !text.trim()} onClick={submit}>
            {copy.reviewMenu}
          </button>
        </>
      )}
    </main>
  );
}

const copy = english.ScanPage;
