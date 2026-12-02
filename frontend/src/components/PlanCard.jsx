// PlanCard.jsx — one plan (name, price, cycle) with a Subscribe button.
// It doesn't call the API itself: the page passes onSubscribe and tells it when it's busy.
import { formatINR } from "../format.js";

export default function PlanCard({ plan, busy, onSubscribe }) {
  return (
    <div className="card plan-card">
      <h2>{plan.name}</h2>
      <p className="price">
        {formatINR(plan.price_inr)}
        <span> / {plan.billing_cycle_days} days</span>
      </p>
      <button className="btn btn-primary" disabled={busy} onClick={() => onSubscribe(plan)}>
        {busy ? "Subscribing…" : "Subscribe"}
      </button>
    </div>
  );
}
