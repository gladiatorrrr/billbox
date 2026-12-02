// ChangePlanForm.jsx — a small dropdown + Save, shown when "Change plan" is clicked.
//
// "Controlled input": the <select> shows whatever is in the planId state, and every
// change updates that state. React state is the single source of truth.
import { useState } from "react";
import { formatINR } from "../format.js";

export default function ChangePlanForm({ plans, currentPlanId, busy, onSave, onClose }) {
  const otherPlans = plans.filter((p) => p.id !== currentPlanId);
  const [planId, setPlanId] = useState(otherPlans[0]?.id);

  function handleSubmit(event) {
    event.preventDefault(); // stop the browser's default "reload the page" form behaviour
    onSave(Number(planId));
  }

  return (
    <form className="change-plan" onSubmit={handleSubmit}>
      <label>
        New plan
        <select value={planId} onChange={(e) => setPlanId(e.target.value)} disabled={busy}>
          {otherPlans.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name} — {formatINR(p.price_inr)}
            </option>
          ))}
        </select>
      </label>
      <p className="hint">The new price applies from your next renewal.</p>
      <div className="actions">
        <button className="btn btn-primary" type="submit" disabled={busy}>
          {busy ? "Saving…" : "Save"}
        </button>
        <button className="btn btn-ghost" type="button" onClick={onClose} disabled={busy}>
          Back
        </button>
      </div>
    </form>
  );
}
