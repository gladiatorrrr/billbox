// PlansPage.jsx — shows the 3 plans; Subscribe creates a subscription and goes to "My subscriptions".
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";

import { api } from "../api.js";
import ErrorMessage from "../components/ErrorMessage.jsx";
import Loading from "../components/Loading.jsx";
import PlanCard from "../components/PlanCard.jsx";
import { useUser } from "../UserContext.jsx";

export default function PlansPage() {
  const { user } = useUser();
  const navigate = useNavigate();

  const [plans, setPlans] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [subscribingId, setSubscribingId] = useState(null); // which plan's button is busy

  function loadPlans() {
    setLoading(true);
    setError(null);
    api
      .getPlans()
      .then(setPlans)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }

  // Load once when the page appears.
  useEffect(loadPlans, []);

  async function handleSubscribe(plan) {
    setSubscribingId(plan.id);
    setError(null);
    try {
      await api.subscribe(user.id, plan.id);
      // Go to the subscriptions page, passing a one-time message along
      navigate("/subscriptions", { state: { message: `Subscribed to ${plan.name}!` } });
    } catch (e) {
      setError(e.message);
      setSubscribingId(null);
    }
  }

  return (
    <section>
      <h1>Plans</h1>
      <p className="muted">Pick a plan. You can change or cancel it any time.</p>
      <ErrorMessage error={error} onRetry={plans.length ? null : loadPlans} />
      {loading ? (
        <Loading text="Loading plans…" />
      ) : (
        <div className="grid">
          {plans.map((plan) => (
            // key: React needs a unique id per list item to update the list efficiently
            <PlanCard key={plan.id} plan={plan} busy={subscribingId === plan.id} onSubscribe={handleSubscribe} />
          ))}
        </div>
      )}
    </section>
  );
}
