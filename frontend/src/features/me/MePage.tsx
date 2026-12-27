import { motion } from "framer-motion";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../lib/api";
import { useAuth } from "../../lib/auth";
import { LANGS } from "../../lib/format";
import { enablePush, isIOS, isStandalone } from "../../lib/push";
import { useToast } from "../../components/ui/Toast";
import { IBell, IChevron } from "../../components/ui/icons";

const GOAL_LABEL: Record<string, string> = { weight_loss: "Lose weight", high_protein: "More protein", muscle_gain: "Build muscle", diabetes_aware: "Steady sugar", maintain: "Stay balanced" };

export default function MePage() {
  const { me, refresh, reset } = useAuth();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  if (!me) return null;
  const p = me.profile, g = me.goal;

  async function notif() {
    setBusy(true);
    try {
      const r = await enablePush();
      if (r !== "granted") { toast(r === "needs-install" ? "Add to Home Screen first (iPhone)" : `Notifications: ${r}`); return; }
      const t = await api.pushTest();
      toast(t.sent ? "Sent! Check your notification banner 🔔" : "No device subscribed yet");
    } catch (e) { toast((e as Error).message); } finally { setBusy(false); }
  }

  return (
    <motion.div className="stack" style={{ gap: 16 }} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}>
      <div className="row" style={{ gap: 14 }}>
        <img src="/brand/biteme-clay.png" alt="" width={64} />
        <div><h1>{p.display_name || "You"}</h1><p className="muted small">{p.diet} · {LANGS.find((l) => l.code === p.language_code)?.native}</p></div>
      </div>
      {g && (
        <div className="card">
          <div className="row between"><h3>🎯 {GOAL_LABEL[g.type]}</h3><Link to="/onboarding" className="small" style={{ color: "var(--clay)", fontWeight: 800 }}>Edit</Link></div>
          <div className="macro" style={{ gridTemplateColumns: "repeat(4,1fr)" }}>
            <div><b>{g.target_kcal}</b>kcal</div><div><b>{g.target_protein_g}g</b>protein</div><div><b>{g.target_carbs_g}g</b>carbs</div><div><b>{g.target_fat_g}g</b>fat</div>
          </div>
        </div>
      )}
      <div className="card">
        <div className="list-row"><span>Voice language</span>
          <select className="input" style={{ width: "auto" }} value={p.language_code} onChange={async (e) => { await api.updateProfile({ language_code: e.target.value }); refresh(); toast("Language updated"); }}>
            {LANGS.map((l) => <option key={l.code} value={l.code}>{l.native}</option>)}
          </select></div>
        <div className="list-row"><span>Allergies</span><span className="muted small">{p.allergies.join(", ") || "None"}</span></div>
        <div className="list-row"><span>Dislikes</span><span className="muted small">{p.dislikes.join(", ") || "None"}</span></div>
      </div>
      <div className="card stack">
        <div className="row" style={{ gap: 8 }}><IBell width={20} /><h3>Notifications</h3></div>
        <p className="muted small">Meal check-ins land in your phone's notification banner.</p>
        {isIOS() && !isStandalone() && <p className="notice">iPhone: Share → Add to Home Screen, then open BiteMe.ai from your home screen.</p>}
        <button className="btn btn--primary" disabled={busy} onClick={notif}>{busy ? "Sending…" : "Enable & send a test notification"}</button>
      </div>
      <button className="btn btn--ghost" onClick={() => confirm("Start fresh? This signs out this anonymous profile.") && reset()}>Start fresh <IChevron width={16} /></button>
      <p className="tiny muted center" style={{ textAlign: "center" }}>BiteMe.ai · nutrition reference: Indian Nutrient Databank (INDB). Estimates only, not medical advice.</p>
    </motion.div>
  );
}
