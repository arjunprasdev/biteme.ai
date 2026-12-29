import GardenPatterns from "../../components/personal/GardenPatterns";
import LocationPanel from "../../components/personal/LocationPanel";
import MemoryPanel from "../../components/personal/MemoryPanel";
import VoicePicker from "../../components/personal/VoicePicker";
import "../../components/personal/personal.css";
import { RUNTIME_ENABLED } from "../../lib/runtime/flags";

/** /you — memory, Garden patterns, location consent and voice. Flag off → a short note, no v3 calls. */
export default function PersonalV3() {
  if (!RUNTIME_ENABLED) return <p className="card">This page needs the new BiteMe.ai runtime.</p>;
  return (
    <div className="pm-page">
      <header className="pm-head">
        <h1>You &amp; BiteMe.ai</h1>
        <p className="pm-muted">What BiteMe.ai knows about you and how it may use it. Everything here can be changed.</p>
      </header>
      <MemoryPanel />
      <GardenPatterns />
      <LocationPanel />
      <VoicePicker />
    </div>
  );
}
