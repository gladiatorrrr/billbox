// SubscriptionsPage.jsx — the user's subscriptions, newest first, with Change plan / Cancel.
//
// Data flow:
//   1. Page appears -> useEffect loads subscriptions + plans from the API -> saved in state
//   2. React draws one <SubscriptionCard> per subscription from that state
//   3. A button calls handleCancel / handleChangePlan -> API returns the UPDATED subscription
//   4. We replace that one item in state -> React re-draws just what changed
import { useCallback, useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import { api } from "../api.js";
import ErrorMessage from "../components/ErrorMessage.jsx";
import Loading from "../components/Loading.jsx";
import SubscriptionCard from "../components/SubscriptionCard.jsx";
import { useUser } from "../UserContext.jsx";

export default function SubscriptionsPage() {
  const { user } = useUser();
  const location = useLocation();
  const navigate = useNavigate();
  // One-time message from the Plans page, e.g. "Subscribed to Premium!"
  const [flash, setFlash] = useState(location.state?.message);

  // Hide the message after 4 s, and remove it from the browser history entry
  // so it doesn't come back on page refresh. The returned function is "cleanup":
  // React runs it if the component disappears before the timer fires.
  useEffect(() => {
    if (!flash) return;
    navigate(location.pathname, { replace: true, state: null });
    const timer = setTimeout(() => setFlash(null), 4000);
    return () => clearTimeout(timer);
  }, [flash]); // eslint-disable-line react-hooks/exhaustive-deps

  const [subscriptions, setSubscriptions] = useState([]);
  const [plans, setPlans] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  // useCallback keeps the same function between renders, so useEffect below
  // only re-runs when user.id changes (not on every render).
  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    // Promise.all = start both requests at once and wait for both
    Promise.all([api.getSubscriptions(user.id), api.getPlans()])
      .then(([subs, allPlans]) => {
        setSubscriptions([...subs].reverse()); // API gives oldest first; show newest first
        setPlans(allPlans);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [user.id]);

  useEffect(load, [load]);

  // Swap one subscription in the list for its updated version from the API.
  function replace(updated) {
    setSubscriptions((current) => current.map((s) => (s.id === updated.id ? updated : s)));
  }

  // These are passed to each card. Errors are NOT caught here: the card catches them
  // and shows the message right under that subscription.
  async function handleCancel(subscription) {
    replace(await api.cancelSubscription(subscription.id));
  }
  async function handleChangePlan(subscription, planId) {
    replace(await api.changePlan(subscription.id, planId));
  }

  return (
    <section>
      <div className="page-header">
        <h1>My subscriptions</h1>
        <button className="btn btn-small" onClick={load} disabled={loading}>
          ↻ Refresh
        </button>
      </div>

      {flash && <p className="success">{flash}</p>}
      <ErrorMessage error={error} onRetry={load} />

      {loading && subscriptions.length === 0 ? (
        <Loading text="Loading your subscriptions…" />
      ) : subscriptions.length === 0 && !error ? (
        <div className="card empty">
          <p>You don't have any subscriptions yet.</p>
          <Link className="btn btn-primary" to="/plans">
            Browse plans
          </Link>
        </div>
      ) : (
        <div className="grid">
          {subscriptions.map((s) => (
            <SubscriptionCard
              key={s.id}
              subscription={s}
              plans={plans}
              onCancel={handleCancel}
              onChangePlan={handleChangePlan}
            />
          ))}
        </div>
      )}
    </section>
  );
}
