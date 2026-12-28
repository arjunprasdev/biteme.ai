import { useJourney } from "../../lib/journey";
import { english } from "../../i18n/en";
import { Mic } from "lucide-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";

import { useSearchParams } from "react-router-dom";
import { useVoice } from "../../App";
import { MacroBar, ProgressRing, stagger, useToast } from "../../components/ui";
import { api } from "../../lib/api";
import { clock, PROV_LABEL, GOAL_LABEL, kcal, SLOT_LABEL, timeAgo } from "../../lib/format";
import type { Slot, Today } from "../../lib/types";
import FollowupSheet from "./FollowupSheet";
import LogSheet, { portion } from "./LogSheet";

export default function TodayPage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["today"], queryFn: api.today });
  const [params, setParams] = useSearchParams();
  const [logSlot, setLogSlot] = useJourney<Slot | null>("logSlot", null, true);
  const toast = useToast();
  const voice = useVoice();
  const followupId = params.get("log");
  const t = q.data;
  const set = (nt?: Today) => {
    if (nt) qc.setQueryData(["today"], nt);
    else void qc.invalidateQueries({ queryKey: ["today"] });
    for (const key of ["timeline", "habits", "next"]) void qc.invalidateQueries({ queryKey: [key] });
  };

  const del = async (id: string) => {
    try {
      await api.deleteMeal(id);
      toast(copy.removed);
      set();
    } catch (e) {
      toast((e as Error).message);
    }
  };
  if (q.error && !t)
    return (
      <div className="card stack" style={{ alignItems: "center", textAlign: "center" }}>
        <b>{copy.couldnTLoadToday}</b>
        <span className="sub">{(q.error as Error).message}</span>
        <button className="btn btn-soft" onClick={() => q.refetch()}>
          {copy.tryAgain}
        </button>
      </div>
    );
  if (!t)
    return (
      <div className="stack">
        {[180, 90, 90].map((h, i) => (
          <div key={i} className="shimmer" style={{ height: h }} />
        ))}
      </div>
    );
  const over = t.consumed.kcal > t.targets.kcal;

  return (
    <div className="stack" style={{ gap: 18 }}>
      <div className="row between">
        <div>
          <h1 className="page-title">{copy.today}</h1>
          <p className="sub">
            {GOAL_LABEL[t.goal_type]} ·{" "}
            {new Date(`${t.date}T12:00:00`).toLocaleDateString("en-IN", {
              weekday: "long",
              day: "numeric",
              month: "short",
            })}
          </p>
        </div>
        {t.habit.streak_days > 0 && <span className="pill">{t.habit.streak_days}</span>}
      </div>

      <motion.div className="card stack" {...stagger(0)} style={{ alignItems: "center" }}>
        <ProgressRing value={t.consumed.kcal} max={t.targets.kcal}>
          <div className="big">{kcal(Math.abs(t.targets.kcal - t.consumed.kcal))}</div>
          <div className="muted" style={{ fontWeight: 700 }}>
            {over ? copy.kcalOver : copy.kcalLeft}
          </div>
        </ProgressRing>
        <div className="stack" style={{ width: "100%", gap: 12 }}>
          <MacroBar
            label={copy.protein}
            value={t.consumed.protein_g}
            target={t.targets.protein_g}
            color="var(--best)"
          />
          <MacroBar
            label={copy.carbs}
            value={t.consumed.carbs_g}
            target={t.targets.carbs_g}
            color="var(--peach)"
          />
          <MacroBar
            label={copy.fat}
            value={t.consumed.fat_g}
            target={t.targets.fat_g}
            color="var(--better)"
          />
          <MacroBar
            label={copy.fibre}
            value={t.consumed.fibre_g}
            target={t.targets.fibre_g}
            color="var(--verified)"
          />
        </div>
      </motion.div>

      <AnimatePresence>
        {t.pending_followups.map((f, i) => (
          <motion.button
            key={f.id}
            className="followup-card"
            {...stagger(1 + i)}
            exit={{ opacity: 0, height: 0 }}
            onClick={() => setParams({ log: f.id })}
          >
            <motion.span
              style={{ fontSize: 30 }}
              animate={{ rotate: [0, -10, 10, 0] }}
              transition={{ repeat: Infinity, repeatDelay: 2.5, duration: 0.6 }}
            >
              ✓
            </motion.span>
            <span className="stack" style={{ gap: 2, flex: 1 }}>
              <b>{f.title}</b>
              <span className="muted">
                {f.top_names.slice(0, 2).join(" · ")} · {timeAgo(f.due_at)}
              </span>
            </span>
            <span className="pill" style={{ background: "var(--clay)", color: "var(--pearl)" }}>
              {copy.answer}
            </span>
          </motion.button>
        ))}
      </AnimatePresence>

      {(Object.keys(SLOT_LABEL) as Slot[]).map((s, i) => {
        const meals = t.meals_by_slot[s] ?? [];
        const k = meals.reduce((a, m) => a + m.totals.kcal, 0);
        return (
          <motion.section key={s} className="slot-block" {...stagger(2 + i)}>
            <div className="slot-title">
              <span>{SLOT_LABEL[s]}</span>
              {k > 0 && (
                <span className="muted">
                  {kcal(k)}
                  {copy.kcal}
                </span>
              )}
            </div>
            {meals.length === 0 ? (
              <button className="empty-slot" onClick={() => setLogSlot(s)}>
                <span>{copy.nothingLogged}</span>
                <span>＋</span>
              </button>
            ) : (
              meals.map((m) => (
                <motion.div key={m.id} className="meal-row" layout>
                  <div className="items">
                    {m.items
                      .map(
                        (it) =>
                          `${it.name} · ${portion(it.servings, null, it.quantity_g)} · ${kcal(it.nutrition.kcal)} kcal · ${PROV_LABEL[it.provenance]}`,
                      )
                      .join(", ")}
                    <div className="muted">
                      {clock(m.eaten_at)} · {m.location === "restaurant" ? copy.eatingOut : copy.home}
                      {m.source === "voice" ? copy.voice : m.source === "followup" ? copy.followUp : ""}
                    </div>
                  </div>
                  <span className="k">{kcal(m.totals.kcal)}</span>
                  <button
                    aria-label={copy.deleteMeal}
                    onClick={() => del(m.id)}
                    style={{ color: "var(--muted)" }}
                  >
                    ✕
                  </button>
                </motion.div>
              ))
            )}
          </motion.section>
        );
      })}

      <motion.section className="stack" {...stagger(7)} style={{ gap: 10 }}>
        <b style={{ fontSize: 17 }}>{copy.yourPatterns}</b>
        {t.habit.insights.length === 0 && <div className="insight info">{copy.logAFewMealsAndPatterns}</div>}
        {t.habit.insights.map((i) => (
          <div key={i.id} className={`insight ${i.tone}`}>
            <span>
              {i.text}
              {i.nudge && <span className="muted">{copy.nowShapingYourPicks}</span>}
            </span>
          </div>
        ))}
        <p className="muted">
          {copy.confidence}
          {t.habit.confidence === "cold"
            ? copy.justGettingToKnowYou
            : t.habit.confidence === "warming"
              ? copy.learning3Days
              : copy.established7Days}
        </p>
      </motion.section>

      <div className="row fab-log" style={{ gap: 8 }}>
        <motion.button
          className="btn btn-soft"
          whileTap={{ scale: 0.95 }}
          onClick={() => voice.open("log")}
          aria-label={copy.logByVoice}
        >
          <Mic size={20} />
        </motion.button>
        <motion.button
          className="btn btn-primary"
          whileTap={{ scale: 0.95 }}
          onClick={() => setLogSlot(t.current_slot)}
        >
          {copy.logMeal}
        </motion.button>
      </div>

      {logSlot && (
        <LogSheet
          open={logSlot !== null}
          slot={logSlot ?? t.current_slot}
          onClose={() => setLogSlot(null)}
          onSaved={set}
        />
      )}
      <FollowupSheet
        id={followupId}
        onClose={() => {
          params.delete("log");
          setParams(params, { replace: true });
        }}
        onSaved={set}
      />
    </div>
  );
}

const copy = english.TodayPage;
