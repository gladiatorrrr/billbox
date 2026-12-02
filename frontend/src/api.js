// api.js — every call to subscription-service goes through here.
//
// Why one helper? So every page gets the same behaviour for free:
//   - the base URL in one place
//   - JSON in, JSON out
//   - readable error messages from the API's {"detail": ...} responses (404 / 409 / 400 / 422)
//   - a clear message when the server isn't running at all

// import.meta.env = Vite's way of reading .env values (only those starting with VITE_)
const API_URL = import.meta.env.VITE_API_URL || "http://localhost:8001";

// Our own error type, so pages can check error.status (e.g. 404 -> "show sign-up form")
export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status; // HTTP status code, or 0 if the server couldn't be reached
  }
}

// Turn the API's error body into one readable sentence.
function errorMessage(status, data) {
  const detail = data?.detail; // ?. = "if data is null, don't crash, just give undefined"

  // 404 / 409 / 400 from our routes: {"detail": "User 5 not found"}
  if (typeof detail === "string") return detail;

  // Validation errors (FastAPI normally 422; our backend turns them into 400):
  // {"detail": [{"loc": ["body", "email"], "msg": "value is not a valid email address"}]}
  if (Array.isArray(detail)) {
    return detail.map((e) => `${e.loc?.at(-1) ?? "input"}: ${e.msg}`).join("; ");
  }
  return `Something went wrong (HTTP ${status}).`;
}

// The one function that actually calls fetch().
async function request(path, { method = "GET", body } = {}) {
  let response;
  try {
    response = await fetch(API_URL + path, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    // fetch() only throws when there's no response at all: server down, wrong URL, or CORS blocked
    throw new ApiError(`Can't reach the BillBox server at ${API_URL}. Is subscription-service running?`, 0);
  }

  // Not every response has a JSON body; if parsing fails we just use null
  const data = await response.json().catch(() => null);

  if (!response.ok) {
    // response.ok is true for status 200-299
    throw new ApiError(errorMessage(response.status, data), response.status);
  }
  return data;
}

// One small function per endpoint. Pages call these, never fetch() directly.
export const api = {
  getPlans: () => request("/plans"),

  getUser: (userId) => request(`/users/${userId}`),
  // encodeURIComponent makes "a+b@x.com" safe inside a URL
  findUserByEmail: (email) => request(`/users/by-email?email=${encodeURIComponent(email)}`),
  createUser: (name, email) => request("/users", { method: "POST", body: { name, email } }),

  getSubscriptions: (userId) => request(`/users/${userId}/subscriptions`),
  subscribe: (userId, planId) => request("/subscriptions", { method: "POST", body: { user_id: userId, plan_id: planId } }),
  changePlan: (subscriptionId, planId) =>
    request(`/subscriptions/${subscriptionId}/plan`, { method: "PATCH", body: { plan_id: planId } }),
  cancelSubscription: (subscriptionId) => request(`/subscriptions/${subscriptionId}/cancel`, { method: "POST" }),

  getPayments: (userId) => request(`/users/${userId}/payments`),
};
