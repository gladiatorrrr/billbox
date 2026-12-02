// BillingPage.jsx — payment history table (newest first, as the API returns it).
import { useCallback, useEffect, useState } from "react";

import { api } from "../api.js";
import ErrorMessage from "../components/ErrorMessage.jsx";
import Loading from "../components/Loading.jsx";
import StatusBadge from "../components/StatusBadge.jsx";
import { formatDate, formatINR } from "../format.js";
import { useUser } from "../UserContext.jsx";

export default function BillingPage() {
  const { user } = useUser();
  const [payments, setPayments] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    api
      .getPayments(user.id)
      .then(setPayments)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [user.id]);

  useEffect(load, [load]);

  return (
    <section>
      <div className="page-header">
        <h1>Billing history</h1>
        <button className="btn btn-small" onClick={load} disabled={loading}>
          ↻ Refresh
        </button>
      </div>
      <ErrorMessage error={error} onRetry={load} />

      {loading && payments.length === 0 ? (
        <Loading text="Loading payments…" />
      ) : payments.length === 0 && !error ? (
        <div className="card empty">
          <p>No payments yet. A payment appears here when a subscription renews.</p>
        </div>
      ) : (
        // The wrapper scrolls sideways on small phones instead of squashing the table
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Date</th>
                <th>Plan</th>
                <th>Amount</th>
                <th>Period</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {payments.map((p) => (
                <tr key={p.id}>
                  <td>{formatDate(p.created_at)}</td>
                  <td>{p.plan_name}</td>
                  <td className="amount">{formatINR(p.amount_inr)}</td>
                  <td>
                    {formatDate(p.period_start)} – {formatDate(p.period_end)}
                  </td>
                  <td>
                    <StatusBadge status={p.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
