import MascotSVG from "./MascotSVG";
import type { LevelRef, MascotMode } from "./types";
export default function Mascot({
  mode,
  level,
  size = 140,
}: {
  mode: MascotMode;
  level?: LevelRef;
  size?: number;
  forceSVG?: boolean;
}) {
  return (
    <div className={`mascot mascot-${mode}`} style={{ width: size, height: size }}>
      <MascotSVG mode={mode} level={level} size={size} />
    </div>
  );
}
