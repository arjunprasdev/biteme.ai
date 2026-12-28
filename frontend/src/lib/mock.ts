/* In-browser sample backend for VITE_DEMO_MODE. Numbers are illustrative demo values, not INDB data. */
import { localIsoDate } from "./format";
import type {
  Envelope,
  FollowupDetail,
  Me,
  Meal,
  MealItem,
  Nutrition,
  ParsedItem,
  RecoItem,
  ScanStatus,
  Slot,
  Today,
  VoiceTurn,
} from "./types";

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const N = (kcal: number, p: number, c: number, f: number, fi = 2, s = 2, na = 300): Nutrition => ({
  kcal,
  protein_g: p,
  carbs_g: c,
  fat_g: f,
  fibre_g: fi,
  sugar_g: s,
  sodium_mg: na,
  sfa_g: f / 3,
});
const uid = () => Math.random().toString(36).slice(2, 10);

const FOODS: Record<string, { n: Nutrition; desc: string }> = {
  chapati: { n: N(106, 3.5, 19, 1.5, 2.6, 0.3, 120), desc: "1 chapati" },
  "dal tadka": { n: N(158, 8.7, 20, 5.3, 4.8, 1.5, 495), desc: "1 katori" },
  rajma: { n: N(188, 9.8, 24, 6, 7.5, 2.3, 480), desc: "1 katori" },
  "steamed rice": { n: N(195, 4, 42, 0.5, 0.6, 0, 3), desc: "1 katori" },
  idli: { n: N(156, 4.8, 32, 0.7, 1.8, 0.4, 312), desc: "3 idli" },
  sambar: { n: N(113, 5.1, 15, 3.6, 3.8, 2.3, 465), desc: "1 katori" },
  "paneer tikka": { n: N(323, 21, 9, 22.5, 1.5, 3.8, 630), desc: "6 pieces" },
  dahi: { n: N(62, 3.5, 4.7, 3.3, 0, 4.7, 46), desc: "1 katori" },
  "masala dosa": { n: N(324, 6.8, 49, 11.7, 3.6, 1.8, 540), desc: "1 dosa" },
  "egg curry": { n: N(225, 13.5, 7.5, 15.8, 1.5, 3, 570), desc: "1 katori" },
  poha: { n: N(203, 3.8, 36, 5.3, 2.3, 2.3, 390), desc: "1 plate" },
};

const item = (
  tier: RecoItem["tier"],
  rank: number,
  name: string,
  n: Nutrition,
  reasons: string[],
  tweaks: string[] = [],
  prov: RecoItem["provenance"] = "demo",
  conf = 0.82,
  price: number | null = null,
  desc = "1 serving",
): RecoItem => ({
  id: uid(),
  tier,
  rank,
  name,
  food_id: null,
  menu_item_id: null,
  nutrition: n,
  provenance: prov,
  confidence: conf,
  serving_desc: desc,
  reasons,
  tweaks,
  score: 0,
  price,
});

function restaurantEnvelope(name = "Spice Route"): Envelope {
  return {
    kind: "restaurant",
    session_id: uid(),
    headline: `Your best bets at ${name}`,
    summary:
      "You have about 1,050 kcal left today; aiming for ~560 at dinner. Factoring in: you've been about 18 g short on protein per day.",
    tiers: {
      best: [
        item(
          "best",
          1,
          "Paneer Tikka",
          N(323, 21, 9, 22, 1.5, 4, 630),
          ["21 g protein — helps your protein gap", "grilled/steamed rather than fried"],
          ["Pair with a salad or raita"],
          "demo",
          0.84,
          280,
          "6 pieces",
        ),
        item(
          "best",
          2,
          "Tandoori Roti + Dal Tadka",
          N(326, 14, 52, 7, 8, 2, 720),
          ["~326 kcal fits your dinner budget (~560)", "8 g fibre keeps you full"],
          [],
          "demo",
          0.8,
          190,
        ),
        item(
          "best",
          3,
          "Tandoori Veg Salad",
          N(240, 15, 14, 13, 5, 6, 480),
          ["15 g protein", "5 g fibre keeps you full"],
          [],
          "estimate",
          0.4,
          240,
        ),
      ],
      better: [
        item(
          "better",
          1,
          "Palak Paneer",
          N(248, 12, 10, 18, 3.8, 3, 600),
          ["12 g protein"],
          ["Ask for less butter/cream"],
          "demo",
          0.78,
          260,
        ),
        item(
          "better",
          2,
          "Veg Biryani",
          N(412, 9.5, 62, 14, 5, 4, 950),
          ["~412 kcal fits your dinner budget (~560)"],
          ["Ask for extra raita, eat ¾ of the rice"],
          "demo",
          0.74,
          240,
        ),
        item(
          "better",
          3,
          "Chole",
          N(225, 9.8, 28, 8, 9, 3, 525),
          ["9 g fibre keeps you full"],
          ["Choose tandoori roti over naan"],
          "demo",
          0.8,
          210,
        ),
      ],
      good: [
        item(
          "good",
          1,
          "Dal Makhani",
          N(233, 9, 21, 13, 6, 1.5, 540),
          ["heavier — fine with the tweak below"],
          ["Ask for less butter/cream"],
          "demo",
          0.8,
          230,
        ),
        item(
          "good",
          2,
          "Butter Naan",
          N(288, 7.6, 45, 8.5, 1.8, 2.7, 470),
          ["fried — okay occasionally"],
          ["Choose tandoori roti over naan"],
          "demo",
          0.8,
          70,
        ),
      ],
    },
    excluded: [
      { name: "Chicken 65", reason: "Not veg" },
      { name: "Mutton Rogan Josh", reason: "Not veg" },
    ],
    context: {
      remaining: { kcal: 1050 },
      meal_budget_kcal: 560,
      slot: "dinner",
      goal_type: "lose_weight",
      nudges: ["protein"],
      habit_confidence: "warming",
    },
    followup: { reminder_id: "rem-demo", due_at: new Date(Date.now() + 7200e3).toISOString() },
    disclaimers: ["Some values are AI estimates (marked ≈). Restaurant portions vary."],
  };
}

function homeEnvelope(q: string): Envelope {
  const dish = q.trim() ? q.trim().replace(/^i (want|feel like) /i, "") : "";
  return {
    kind: "home",
    session_id: uid(),
    headline: dish
      ? `Making ${dish[0].toUpperCase() + dish.slice(1)}? Here's how it fits today`
      : "Dinner ideas for home",
    summary:
      "You have about 1,050 kcal left today; aiming for ~560 at dinner. Ranked for your weight-loss goal.",
    tiers: {
      best: [
        item(
          "best",
          1,
          "Rajma",
          FOODS.rajma.n,
          ["~188 kcal fits your dinner budget (~560)", "7 g fibre keeps you full"],
          ["Add a katori of dahi for protein"],
          "demo",
          0.85,
          null,
          "1 katori",
        ),
        item(
          "best",
          2,
          "Moong Dal Chilla",
          N(186, 10.8, 24, 5.4, 4.2, 1.2, 336),
          ["11 g protein", "~186 kcal fits your dinner budget"],
          [],
          "demo",
          0.82,
          null,
          "2 chilla",
        ),
        item(
          "best",
          3,
          "Palak Paneer + 1 Chapati",
          N(354, 15.5, 29, 19.5, 6.4, 3, 720),
          ["15 g protein"],
          ["Cook with 1 tsp oil per serving"],
          "demo",
          0.8,
        ),
      ],
      better: [
        item(
          "better",
          1,
          "Chole",
          N(225, 9.8, 28, 8, 9, 3, 525),
          ["9 g fibre keeps you full"],
          [],
          "demo",
          0.82,
          null,
          "1 katori",
        ),
        item(
          "better",
          2,
          "Veg Pulao",
          N(290, 6, 48, 8, 3, 2, 420),
          ["~290 kcal fits your dinner budget"],
          ["Serve a smaller katori and add salad"],
          "demo",
          0.8,
        ),
      ],
      good: [
        item(
          "good",
          1,
          "Rajma Chawal (full plate)",
          N(580, 16, 96, 12, 10, 3, 700),
          ["heavier (~580 kcal) — fine with the tweak below"],
          ["Serve a smaller katori and add salad"],
          "demo",
          0.8,
        ),
      ],
    },
    excluded: [],
    context: {
      remaining: { kcal: 1050 },
      meal_budget_kcal: 560,
      slot: "dinner",
      goal_type: "lose_weight",
      nudges: ["protein"],
      requested: dish ? [dish] : [],
    },
    followup: { reminder_id: "rem-demo", due_at: new Date(Date.now() + 7200e3).toISOString() },
    disclaimers: [],
  };
}

const sum = (items: { nutrition: Nutrition }[]): Nutrition =>
  items.reduce(
    (a, i) => {
      (Object.keys(a) as (keyof Nutrition)[]).forEach(
        (k) => (a[k] = Math.round((a[k] + (i.nutrition[k] || 0)) * 10) / 10),
      );
      return a;
    },
    N(0, 0, 0, 0, 0, 0, 0),
  );

const at = (h: number, m: number) => {
  const d = new Date();
  d.setHours(h, m, 0, 0);
  return d.toISOString();
};
let meals: Meal[] = [
  {
    id: "m1",
    eaten_at: at(8, 40),
    slot: "breakfast",
    location: "home",
    source: "manual",
    items: [
      {
        name: "Poha",
        food_id: null,
        servings: 1,
        quantity_g: 150,
        nutrition: FOODS.poha.n,
        provenance: "demo",
        confidence: 0.85,
      },
      {
        name: "Masala chai",
        food_id: null,
        servings: 1,
        quantity_g: 150,
        nutrition: N(83, 2.7, 12, 2.7, 0, 10.5, 38),
        provenance: "demo",
        confidence: 0.85,
      },
    ],
    totals: N(0, 0, 0, 0),
  },
  {
    id: "m2",
    eaten_at: at(13, 15),
    slot: "lunch",
    location: "home",
    source: "voice",
    items: [
      {
        name: "Chapati",
        food_id: null,
        servings: 2,
        quantity_g: 80,
        nutrition: { ...FOODS.chapati.n, kcal: 212, protein_g: 7, carbs_g: 38, fat_g: 3 },
        provenance: "demo",
        confidence: 0.86,
      },
      {
        name: "Dal tadka",
        food_id: null,
        servings: 1,
        quantity_g: 150,
        nutrition: FOODS["dal tadka"].n,
        provenance: "demo",
        confidence: 0.84,
      },
      {
        name: "Dahi",
        food_id: null,
        servings: 1,
        quantity_g: 100,
        nutrition: FOODS.dahi.n,
        provenance: "demo",
        confidence: 0.9,
      },
    ],
    totals: N(0, 0, 0, 0),
  },
];
let followups: Today["pending_followups"] = [
  {
    id: "rem-demo",
    status: "sent",
    due_at: new Date(Date.now() - 600e3).toISOString(),
    title: "What did you end up ordering? 🍽️",
    body: "Tap to log it in seconds — it sharpens your next picks.",
    reco_kind: "restaurant",
    slot: "snack",
    top_names: ["Paneer Tikka", "Tandoori Roti + Dal Tadka", "Palak Paneer"],
    session_id: "s-demo",
  },
];

function mealDate(m: Meal): string {
  return m.local_date ?? localIsoDate(new Date(m.eaten_at));
}

function today(targetDate?: string): Today {
  const todayIso = localIsoDate();
  const date = targetDate || todayIso;
  const isToday = date === todayIso;
  const targets = {
    kcal: 1700,
    protein_g: 82,
    carbs_g: 212,
    fat_g: 53,
    fibre_g: 30,
    sugar_g: 25,
    sodium_mg: 2000,
  };
  const dayMeals = meals.filter((m) => mealDate(m) === date);
  const by: Record<Slot, Meal[]> = { breakfast: [], lunch: [], snack: [], dinner: [] };
  dayMeals.forEach((m) => by[m.slot].push({ ...m, totals: sum(m.items) }));
  const consumed = sum(dayMeals.flatMap((m) => m.items));
  const distinctDays = new Set(meals.map(mealDate)).size;
  const confidence = distinctDays < 3 ? "cold" : distinctDays < 7 ? "warming" : "established";
  return {
    date,
    goal_type: "lose_weight",
    targets,
    consumed,
    remaining: { kcal: targets.kcal - consumed.kcal, protein_g: targets.protein_g - consumed.protein_g },
    current_slot: "dinner",
    meal_budget_kcal: isToday ? 560 : 0,
    meals_by_slot: by,
    pending_followups: isToday ? followups : [],
    next_followup_at: null,
    habit: {
      confidence,
      streak_days: Math.max(4, distinctDays),
      insights: [
        {
          id: "protein_gap",
          tone: "focus",
          text: "You've been about 18 g short on protein per day (hit it 1 of 5 days).",
          nudge: "protein",
          evidence: 5,
        },
        { id: "streak", tone: "win", text: "4-day logging streak.", nudge: null, evidence: 4 },
        {
          id: "eats_out",
          tone: "info",
          text: "You eat out often — menu scans will matter most for you.",
          nudge: null,
          evidence: 5,
        },
      ],
    },
  };
}

function parse(text: string): ParsedItem[] {
  return text
    .split(/,|\band\b|\+/i)
    .map((p) => p.trim())
    .filter(Boolean)
    .map((p) => {
      const m = p.match(/^(\d+(?:\.\d+)?|a|an|one|two|three)\s+(?:katori\s+(?:of\s+)?)?(.+)$/i);
      const qty = m
        ? isNaN(+m[1])
          ? (({ a: 1, an: 1, one: 1, two: 2, three: 3 } as Record<string, number>)[m[1].toLowerCase()] ?? 1)
          : +m[1]
        : 1;
      const name = (m ? m[2] : p)
        .toLowerCase()
        .replace(/^roti$/, "chapati")
        .replace(/s$/, "");
      const key = Object.keys(FOODS).find((k) => name.includes(k) || k.includes(name));
      const base = key ? FOODS[key].n : N(180, 5, 24, 7);
      const n = Object.fromEntries(
        Object.entries(base).map(([k, v]) => [k, Math.round(v * qty * 10) / 10]),
      ) as unknown as Nutrition;
      return {
        name: m ? m[2] : p,
        matched_name: key ? key[0].toUpperCase() + key.slice(1) : null,
        food_id: null,
        servings: qty,
        quantity_g: null,
        serving_desc: key ? FOODS[key].desc : "1 serving",
        nutrition: n,
        provenance: key ? "demo" : "estimate",
        confidence: key ? 0.85 : 0.4,
      };
    });
}

let scanStarted = 0;
const previews = new Map<string, Envelope>();
const profileDraft: Record<string, unknown> = {};
const reviews = new Map<string, boolean>();
function remember(env: Envelope) {
  if (env.followup) {
    env.followup.reminder_id = uid();
    previews.set(env.followup.reminder_id, env);
  }
  return env;
}
function choosePreview(rid: string, id: string) {
  const env = previews.get(rid);
  const dish =
    env &&
    Object.values(env.tiers)
      .flat()
      .find((it) => it.id === id);
  if (!env || !dish) throw Error("Choose a dish from this preview first.");
  followups = followups.filter((f) => f.id !== rid);
  followups.unshift({
    id: rid,
    chosen_id: id,
    chosen_name: dish.name,
    status: "scheduled",
    due_at: env.followup!.due_at,
    title: "Confirm your meal",
    body: "",
    reco_kind: env.kind,
    slot: env.context.slot ?? "dinner",
    top_names: [dish.name],
    session_id: env.session_id,
  });
  return { ok: true };
}
const previewHome = remember(homeEnvelope(""));
Object.values(previewHome.tiers)
  .flat()
  .forEach((it, i) => {
    it.food_id = i + 1;
  });

export const mock = {
  reference: async () => ({ name: "Preview", serving_g: null, ingredients: [] }),
  nextMeal: async () => previewHome,
  chooseHome: async (food_id: number) => {
    const it = Object.values(previewHome.tiers)
      .flat()
      .find((i) => i.food_id === food_id);
    if (!it?.id) throw Error("Not in this preview");
    return choosePreview(previewHome.followup!.reminder_id, it.id);
  },
  meals: async () => [...meals].sort((a, b) => b.eaten_at.localeCompare(a.eaten_at)),
  feedback: async (id: string, accurate: boolean) => {
    reviews.set(id, accurate);
    return { ok: true };
  },
  choose: async (rid: string, id: string) => choosePreview(rid, id),
  review: async (files: Blob[], text: string) => ({
    items: (text.trim()
      ? text.split("\n").filter(Boolean)
      : files.length
        ? ["Paneer Tikka", "Palak Paneer", "Chole"]
        : []
    ).map((name) => ({ name, matched: false })),
  }),
  rankMenu: async (lines: { name: string }[], restaurant: string) => {
    const env = restaurantEnvelope(restaurant || "this table");
    const items = Object.values(env.tiers).flat();
    env.tiers = { best: [], better: [], good: [] };
    env.excluded = [];
    for (const line of lines) {
      const it = items.find((i) => i.name.toLowerCase() === line.name.trim().toLowerCase());
      if (it) env.tiers[it.tier].push(it);
      else env.excluded.push({ name: line.name, reason: "No data in this preview" });
    }
    return remember(env);
  },
  me: async (): Promise<Me> => ({
    user_id: "demo",
    push_public_key: null,
    goal: { id: "g", type: "lose_weight", targets: today().targets },
    profile: {
      user_id: "demo",
      display_name: "Arjun",
      sex: "male",
      birth_year: 1994,
      height_cm: 175,
      weight_kg: 78,
      activity_level: "light",
      diet_pref: "veg",
      allergies: [],
      conditions: [],
      region_state: "Karnataka",
      preferred_language: "en-IN",
      timezone: "Asia/Kolkata",
      quiet_start: "22:00",
      quiet_end: "07:30",
      ...profileDraft,
      onboarded: localStorage.getItem("bm-demo-onboarded") === "1",
    },
  }),
  putProfile: async (b: Record<string, unknown>) => {
    Object.assign(profileDraft, b);
    if (b.complete_onboarding) localStorage.setItem("bm-demo-onboarded", "1");
    await wait(400);
    return mock.me();
  },
  homeReco: async (b: { text?: string; dishes?: string[] }) => {
    await wait(1300);
    return remember(homeEnvelope(b.text || b.dishes?.join(", ") || ""));
  },
  createScan: async () => {
    scanStarted = Date.now();
    await wait(500);
    return { scan_id: "scan-demo" };
  },
  getScan: async (): Promise<ScanStatus> => {
    const t = Date.now() - scanStarted;
    const status = t < 1500 ? "reading" : t < 3000 ? "matching" : t < 4200 ? "ranking" : "done";
    return {
      id: "scan-demo",
      status,
      error: null,
      restaurant_name: "Spice Route",
      envelope: status === "done" ? restaurantEnvelope() : null,
    };
  },
  today: async () => {
    await wait(250);
    return today();
  },
  intakeForDay: async (date: string) => {
    await wait(250);
    return today(date);
  },
  parseMeal: async (text: string) => {
    await wait(700);
    return { items: parse(text), slot: null };
  },
  logMeal: async (b: { slot: Slot; location?: string; local_date?: string; items: Omit<MealItem, "id">[] }) => {
    await wait(500);
    const localDate = b.local_date || localIsoDate();
    const eatenAt = b.local_date && b.local_date !== localIsoDate()
      ? new Date(`${b.local_date}T13:00:00`).toISOString()
      : new Date().toISOString();
    meals = [
      ...meals,
      {
        id: uid(),
        eaten_at: eatenAt,
        local_date: localDate,
        slot: b.slot,
        location: b.location ?? "home",
        source: "manual",
        items: b.items as MealItem[],
        totals: N(0, 0, 0, 0),
      },
    ];
    return { meal_id: uid(), local_date: localDate, today: today() };
  },
  deleteMeal: async (id: string) => {
    meals = meals.filter((m) => m.id !== id);
    return { ok: true };
  },
  reminder: async (id: string): Promise<FollowupDetail> => {
    const env = previews.get(id) ?? restaurantEnvelope();
    const f = followups.find((x) => x.id === id) ?? followups[0];
    return {
      ...(f ?? {
        id,
        status: "sent",
        due_at: new Date().toISOString(),
        title: "What did you end up ordering?",
        body: "",
        reco_kind: "restaurant",
        slot: "dinner",
        top_names: [],
        session_id: "s",
      }),
      answerable: true,
      choices: Object.values(env.tiers)
        .flat()
        .map((i) => ({
          id: i.id!,
          tier: i.tier,
          rank: i.rank,
          name: i.name,
          food_id: null,
          nutrition: i.nutrition,
          provenance: i.provenance,
          confidence: i.confidence,
          serving_desc: i.serving_desc,
        })),
    };
  },
  answerReminder: async (id: string, b: { slot: Slot; items: Omit<MealItem, "id">[] }) => {
    followups = followups.filter((f) => f.id !== id);
    return mock.logMeal(b);
  },
  dismissReminder: async (id: string) => {
    followups = followups.filter((f) => f.id !== id);
    return { ok: true };
  },
  testFollowup: async () => ({ reminder_id: "rem-demo", due_in_sec: 20 }),
  habits: async () => {
    const days = new Set(meals.map(mealDate)).size;
    const extraDays = Math.max(0, days - 1);
    const totalDays = 6 + extraDays;
    return {
      stats: {
        confidence: totalDays < 3 ? "cold" : totalDays < 7 ? "warming" : "established",
        streak_days: 4 + extraDays,
        days_logged_total: totalDays,
        days_logged_28: totalDays,
        days_logged_7: Math.min(7, 5 + extraDays),
        avg_kcal_7: 1640,
        avg_protein_7: 64,
        avg_fibre_7: 22,
        protein_hit_days_7: 1,
        completed_days_7: 5,
        eat_out_share_7: 0.43,
        fried_share_7: 0.18,
      },
      insights: today().habit.insights.map((i) => ({ ...i, accurate: reviews.get(i.id) })),
    };
  },
  voiceTurn: async (): Promise<VoiceTurn> => {
    await wait(1400);
    return mock.voiceText("I feel like rajma tonight");
  },
  voiceText: async (text: string): Promise<VoiceTurn> => {
    await wait(900);
    if (/\b(had|ate|drank)\b/i.test(text)) {
      const items = parse(text.replace(/^.*?\b(had|ate|drank)\b/i, ""));
      return {
        transcript: text,
        language: "en-IN",
        intent: "log_meal",
        reply_text: `Got it: ${items.map((i) => i.matched_name ?? i.name).join(", ")}. That's about ${Math.round(items.reduce((a, i) => a + i.nutrition.kcal, 0))} calories. Tap confirm to log it.`,
        card: { type: "log_confirm", slot: null, items },
        audio_b64: null,
      };
    }
    if (/calorie|left|progress|protein/i.test(text)) {
      const t = today();
      return {
        transcript: text,
        language: "en-IN",
        intent: "intake_query",
        reply_text: `So far today you've had ${Math.round(t.consumed.kcal)} of ${t.targets.kcal} calories. About ${Math.round(t.remaining.kcal ?? 0)} left.`,
        card: { type: "intake", today: t },
        audio_b64: null,
      };
    }
    const env = homeEnvelope(text.replace(/^i (feel like|want)\s*/i, "").replace(/\s*tonight$/i, ""));
    return {
      transcript: text,
      language: "en-IN",
      intent: "home_meal",
      reply_text: `${env.headline}. Top pick: Rajma, about 188 calories and 10 grams of protein. Tip: add a katori of dahi for protein.`,
      card: { type: "reco", envelope: env },
      audio_b64: null,
    };
  },
  pushKey: async () => ({ key: null }),
  pushSubscribe: async () => ({ ok: true }),
  pushTest: async () => ({ sent: 0, errors: ["Demo mode — push needs the backend"] }),
};
