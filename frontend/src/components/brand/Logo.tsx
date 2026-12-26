import { Link } from "react-router-dom";
export default function Logo({ size = 34 }: { size?: number }) {
  return (
    <Link to="/" className="logo" aria-label="BiteMe.ai home">
      <img src="/brand/biteme-mark.png" alt="" style={{ width: size }} />
      <b>BiteMe<span>.ai</span></b>
    </Link>
  );
}
