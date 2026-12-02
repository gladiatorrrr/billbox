// format.js — small helpers for showing money and dates. No React here, just functions.

// 799 -> "₹799", 1299 -> "₹1,299"  (Indian digit grouping)
export function formatINR(amount) {
  return "₹" + amount.toLocaleString("en-IN");
}

// "2026-12-09" or "2026-12-02T11:31:36Z" -> "09 Dec 2026"
export function formatDate(value) {
  // A plain date ("2026-12-09") would be read as UTC midnight and could show the previous
  // day in some timezones, so we read it as LOCAL midnight instead.
  const date = value.length === 10 ? new Date(value + "T00:00:00") : new Date(value);
  return date.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
}

// Whole days from today until "2026-12-09". Negative if it's in the past.
export function daysUntil(isoDate) {
  const [y, m, d] = isoDate.split("-").map(Number);
  const now = new Date();
  // Compare calendar dates only (no hours), using UTC numbers so daylight-saving can't shift it
  const target = Date.UTC(y, m - 1, d);
  const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.round((target - today) / 86_400_000); // ms in a day
}

// "2026-12-09" minus 7 days -> "2026-12-02"
export function addDays(isoDate, days) {
  const [y, m, d] = isoDate.split("-").map(Number);
  const date = new Date(Date.UTC(y, m - 1, d + days));
  return date.toISOString().slice(0, 10);
}
