// StatusBadge.jsx — a coloured pill for a subscription or payment status.
// The colour comes from CSS: .badge-active, .badge-cancelled, ... (see index.css)
const LABELS = {
  ACTIVE: "Active",
  REMINDER_SENT: "Reminder sent",
  CONFIRMED: "Confirmed",
  CANCELLED: "Cancelled",
  EXPIRED: "Expired",
  SUCCESS: "Paid",
  FAILED: "Failed",
};

export default function StatusBadge({ status }) {
  return <span className={`badge badge-${status.toLowerCase()}`}>{LABELS[status] ?? status}</span>;
}
