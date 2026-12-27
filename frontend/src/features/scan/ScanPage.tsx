import { motion } from "framer-motion";
import { useNavigate } from "react-router-dom";
import MenuCapture from "./MenuCapture";

export default function ScanPage() {
  const nav = useNavigate();
  return (
    <motion.div className="stack" style={{ gap: 18 }} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }}>
      <div>
        <h1>Scan a menu</h1>
        <p className="muted">I'll sort every dish into Best, Better and Good for your goal.</p>
      </div>
      <MenuCapture onComplete={(sid) => nav(`/reco/${sid}`)} />
    </motion.div>
  );
}
