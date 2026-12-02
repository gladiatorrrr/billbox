// SubscriptionCard.jsx — one subscription: plan, status, dates, hint, and its two buttons.
//
// The card keeps its OWN small state (is it busy? an error? is the change-plan form open?).
// The actual API calls are done by the page (onCancel / onChangePlan), which then updates
// its list -> React re-renders this card with the new subscription data.
import { useState } from "react";

import { daysUntil, formatDate, formatINR } from "../format.js";
import ChangePlanForm from "./ChangePlanForm.jsx";
import ErrorMessage from "./ErrorMessage.jsx";
import ReminderHint from "./ReminderHint.jsx";
import StatusBadge from "./StatusBadge.jsx";

export default function SubscriptionCard({ subscription, plans, onCancel, onChangePlan }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [changing, setChanging] = useState(false); // is the change-plan form open?

  const { plan, status } = subscription;
  const finished = status === "CANCELLED" || status === "EXPIRED"; // can't change these any more
  const daysLeft = daysUntil(subscription.renewal_date);

  // Shared pattern for both buttons: mark busy, clear old error, run the action, show any error.
  async function run(action) {
    setBusy(true);
    setError(null);
    try {
      await action();
      return true;
    } catch (e) {
      setError(e.message); // ApiError messages are already human-readable
      return false;
    } finally {
      setBusy(false); // runs whether it worked or not
    }
  }

  function handleCancel() {
    if (!window.confirm(`Cancel your ${plan.name} plan? It won't renew on ${formatDate(subscription.renewal_date)}.`)) return;
    run(() => onCancel(subscription));
  }

  async function handleChangePlan(newPlanId) {
    const ok = await run(() => onChangePlan(subscription, newPlanId));
    if (ok) setChanging(false); // close the form only if it worked
  }

  return (
    <div className="card sub-card">
      <div className="sub-header">
        <div>
          <h2>{plan.name}</h2>
          <p className="muted">
            {formatINR(plan.price_inr)} / {plan.billing_cycle_days} days
          </p>
        </div>
        <StatusBadge status={status} />
      </div>

      <dl className="details">
        <div>
          <dt>Started</dt>
          <dd>{formatDate(subscription.start_date)}</dd>
        </div>
        <div>
          <dt>{status === "EXPIRED" ? "Ended" : "Renews"}</dt>
          <dd>{formatDate(subscription.renewal_date)}</dd>
        </div>
        {!finished && (
          <div>
            <dt>Days left</dt>
            <dd>{daysLeft > 0 ? daysLeft : "Today"}</dd>
          </div>
        )}
      </dl>

      <ReminderHint subscription={subscription} />
      <ErrorMessage error={error} />

      {changing ? (
        <ChangePlanForm
          plans={plans}
          currentPlanId={plan.id}
          busy={busy}
          onSave={handleChangePlan}
          onClose={() => setChanging(false)}
        />
      ) : (
        !finished && (
          <div className="actions">
            <button className="btn" onClick={() => setChanging(true)} disabled={busy}>
              Change plan
            </button>
            <button className="btn btn-danger" onClick={handleCancel} disabled={busy}>
              {busy ? "Cancelling…" : "Cancel"}
            </button>
          </div>
        )
      )}
    </div>
  );
}
