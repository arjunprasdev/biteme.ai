import { animate, useMotionValue, useTransform, motion } from "framer-motion";
import { useEffect } from "react";
/** Animated number that counts up — small delight on targets and budgets. */
export default function Count({ to, duration = 1.1 }: { to: number; duration?: number }) {
  const v = useMotionValue(0);
  const r = useTransform(v, (x) => Math.round(x).toLocaleString("en-IN"));
  useEffect(() => { const c = animate(v, to, { duration, ease: [0.2, 0.8, 0.2, 1] }); return c.stop; }, [to, duration, v]);
  return <motion.span>{r}</motion.span>;
}
