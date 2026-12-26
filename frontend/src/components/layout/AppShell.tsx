import { AnimatePresence, motion } from "framer-motion";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import Logo from "../brand/Logo";
import { IHome, IMic, IScan, IToday, IUser } from "../ui/icons";
import { useVoice } from "../../features/voice/VoiceContext";
import { haptic } from "../../lib/format";

const Tab = ({ to, label, icon }: { to: string; label: string; icon: React.ReactNode }) => (
  <NavLink to={to} end className={({ isActive }) => (isActive ? "active" : "")} onClick={() => haptic(6)}>
    {({ isActive }) => (<>{isActive && <motion.span layoutId="pip" className="pip" />}{icon}{label}</>)}
  </NavLink>
);

export default function AppShell() {
  const loc = useLocation();
  const voice = useVoice();
  return (
    <div className="shell">
      <div className="ambient" aria-hidden><i /><i /><i /></div>
      <header className="topbar"><Logo /></header>
      <main className="page">
        <AnimatePresence mode="wait">
          <motion.div key={loc.pathname} initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -10 }} transition={{ duration: 0.28, ease: [0.2, 0.8, 0.2, 1] }}>
            <Outlet />
          </motion.div>
        </AnimatePresence>
      </main>
      <nav className="nav" aria-label="Main">
        <Tab to="/" label="Home" icon={<IHome />} />
        <Tab to="/scan" label="Scan" icon={<IScan />} />
        <motion.button className="mic" aria-label="Talk to BiteMe" whileTap={{ scale: 0.9 }} onClick={() => { haptic(15); voice.open(); }}><IMic /></motion.button>
        <Tab to="/soon/today" label="Today" icon={<IToday />} />
        <Tab to="/me" label="Me" icon={<IUser />} />
      </nav>
    </div>
  );
}
