import { useJourney } from "../../lib/journey";
import { english } from "../../i18n/en";
import { Mic } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { Scene } from "../../design-system/Food";
import { useState } from "react";
import { useVoice } from "../../App";
import EnvelopeView from "../../components/Envelope";
import { useToast } from "../../components/ui";
import { api } from "../../lib/api";
import type { Envelope } from "../../lib/types";

const CRAVINGS = [
  "Rajma chawal",
  "Paneer something",
  "Light khichdi",
  "Dosa",
  "High-protein dinner",
  "Quick 15-min meal",
];
const PANTRY = ["paneer", "dal", "rice", "eggs", "spinach", "potato", "chana", "curd", "oats", "capsicum"];

export default function CookPage() {
  const [text, setText] = useJourney("text", "");
  const [ingredients, setIngredients] = useJourney<string[]>("ingredients", []);
  const [quick, setQuick] = useJourney("quick", false);
  const [busy, setBusy] = useState(false);
  const [env, setEnv] = useJourney<Envelope | null>("env", null, true);
  const toast = useToast();
  const voice = useVoice();
  const qc = useQueryClient();

  const go = async (t = text) => {
    setBusy(true);
    try {
      setEnv(await api.homeReco({ text: t || undefined, ingredients, quick }));
      qc.invalidateQueries({ queryKey: ["today"] });
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const toggle = (i: string) => setIngredients((x) => (x.includes(i) ? x.filter((y) => y !== i) : [...x, i]));

  return (
    <div className="stack" style={{ gap: 18 }}>
      <div className="row between">
        <div>
          <h1 className="page-title">{copy.cookAtHome}</h1>
          <p className="sub">{copy.yourCravingMadeToFitToday}</p>
        </div>
        {env && (
          <button className="btn btn-ghost" onClick={() => setEnv(null)}>
            {copy.new}
          </button>
        )}
      </div>
      <AnimatePresence mode="wait">
        {env ? (
          <motion.div key="r" initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
            <EnvelopeView env={env} />
          </motion.div>
        ) : (
          <motion.div
            key="f"
            className="stack"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
          >
            <Scene name="kitchen" />
            <div className="card stack">
              <div className="field">
                <label htmlFor="crave">{copy.whatAreYouInTheMood}</label>
                <textarea
                  id="crave"
                  className="input"
                  placeholder={copy.iFeelLikeRajmaTonightOr}
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                />
              </div>
              <div className="chips">
                {CRAVINGS.map((c) => (
                  <button
                    key={c}
                    className="chip"
                    onClick={() => {
                      setText(c);
                    }}
                  >
                    {c}
                  </button>
                ))}
              </div>
            </div>
            <div className="card stack">
              <b>{copy.inYourKitchen}</b>
              <div className="chips">
                {PANTRY.map((p) => (
                  <button
                    key={p}
                    className="chip"
                    aria-pressed={ingredients.includes(p)}
                    onClick={() => toggle(p)}
                  >
                    {p}
                  </button>
                ))}
              </div>
              <label className="row" style={{ fontWeight: 700 }}>
                <input type="checkbox" checked={quick} onChange={(e) => setQuick(e.target.checked)} />
                {copy.under20Minutes}
              </label>
            </div>
            <div className="row">
              <button className="btn btn-soft" onClick={() => voice.open("cook")} aria-label={copy.sayIt}>
                <Mic size={18} />
              </button>
              <button className="btn btn-primary" style={{ flex: 1 }} disabled={busy} onClick={() => go()}>
                {busy ? (
                  <motion.span
                    animate={{ rotate: 360 }}
                    transition={{ repeat: Infinity, duration: 1, ease: "linear" }}
                  >
                    ◌
                  </motion.span>
                ) : null}{" "}
                {busy ? copy.thinking : text || ingredients.length ? copy.makeItFitMyDay : copy.surpriseMe}
              </button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

const copy = english.CookPage;
