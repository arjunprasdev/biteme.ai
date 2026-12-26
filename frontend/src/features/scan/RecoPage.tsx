import { useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { useParams } from "react-router-dom";
import { api } from "../../lib/api";
import EnvelopeRenderer from "../../cards/EnvelopeRenderer";
import { useVoice } from "../voice/VoiceContext";

export default function RecoPage() {
  const { id = "" } = useParams();
  const q = useQuery({ queryKey: ["reco", id], queryFn: () => api.recommendation(id) });
  const voice = useVoice();
  return (
    <motion.div className="stack" style={{ gap: 16 }} initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
      <div className="row between">
        <h1>Your picks</h1>
        <button className="btn btn--soft" onClick={() => voice.open({ recommendationSessionId: id })}>Ask BiteMe</button>
      </div>
      {q.isLoading && [0, 1, 2].map((i) => <div key={i} className="skeleton" style={{ height: 110 }} />)}
      {q.error && <p className="notice notice--err">{(q.error as Error).message}</p>}
      {q.data && <EnvelopeRenderer cards={q.data.cards} />}
    </motion.div>
  );
}
