// LoginPage.jsx — demo login: type your email; if we know you, you're in.
// If not (404), the page asks for your name and creates the account.
// ⚠️ Not real authentication: there's no password. See UserContext.jsx and the README.
import { useState } from "react";
import { Navigate, useNavigate } from "react-router-dom";

import { api } from "../api.js";
import ErrorMessage from "../components/ErrorMessage.jsx";
import { useUser } from "../UserContext.jsx";

export default function LoginPage() {
  const { user, login } = useUser();
  const navigate = useNavigate();

  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [step, setStep] = useState("email"); // "email" -> "signup" if the email is new
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  if (user) return <Navigate to="/subscriptions" replace />; // already logged in

  function finish(userFromApi) {
    login(userFromApi);
    navigate("/subscriptions");
  }

  async function handleEmail(event) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      finish(await api.findUserByEmail(email.trim()));
    } catch (e) {
      if (e.status === 404) setStep("signup"); // new email -> ask for a name
      else setError(e.message);                // e.g. "email: value is not a valid email address"
    } finally {
      setBusy(false);
    }
  }

  async function handleSignup(event) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      finish(await api.createUser(name.trim(), email.trim()));
    } catch (e) {
      setError(e.message); // e.g. 409 "Email ... is already registered"
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card login-card">
      <h1>{step === "email" ? "Welcome to BillBox" : "Create your account"}</h1>
      <p className="muted">Demo login: no password. Anyone with your email can sign in as you.</p>

      <form onSubmit={step === "email" ? handleEmail : handleSignup} className="form">
        <label>
          Email
          <input
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            disabled={busy || step === "signup"}
            placeholder="you@example.com"
            autoFocus
          />
        </label>

        {step === "signup" && (
          <label>
            Your name
            <input required value={name} onChange={(e) => setName(e.target.value)} disabled={busy} autoFocus />
          </label>
        )}

        <ErrorMessage error={error} />

        <button className="btn btn-primary" type="submit" disabled={busy}>
          {busy ? "Please wait…" : step === "email" ? "Continue" : "Sign up"}
        </button>
        {step === "signup" && (
          <button type="button" className="btn btn-ghost" onClick={() => setStep("email")} disabled={busy}>
            Use a different email
          </button>
        )}
      </form>
    </div>
  );
}
