// ReminderHint.jsx — one helpful sentence about what happens next with this subscription.
import { addDays, daysUntil, formatDate } from "../format.js";

export default function ReminderHint({ subscription }) {
  const { status, renewal_date: renewal } = subscription; // pull two fields out of the object
  const daysLeft = daysUntil(renewal);
  let text;

  if (status === "CONFIRMED") {
    text = `You chose to continue: it renews on ${formatDate(renewal)}. No more reminder emails.`;
  } else if (status === "CANCELLED") {
    text = `Cancelled: it ends on ${formatDate(renewal)}. No more reminder emails.`;
  } else if (status === "EXPIRED") {
    text = "This subscription has ended.";
  } else if (daysLeft <= 0) {
    text = "Renewal is being processed today.";
  } else if (daysLeft <= 7) {
    text = "Reminder emails are being sent (7, 3 and 1 days before). Use the email to Continue or Cancel.";
  } else {
    text = `Reminder emails start 7 days before renewal (on ${formatDate(addDays(renewal, -7))}).`;
  }

  return <p className="hint">🔔 {text}</p>;
}
