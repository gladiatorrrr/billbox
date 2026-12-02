# BillBox dashboard (frontend)

React + Vite + React Router. Talks to **subscription-service** (`http://localhost:8001`) with plain `fetch`.

> ⚠️ **The login is NOT real authentication.** You type an email and the app stores that
> user's id in your browser's `localStorage`. There is no password: anyone who knows an
> email can open that person's dashboard. It's only for demoing locally. A real app would
> use passwords / magic links / OAuth and a token checked by the backend on every request.

## Run

```bash
# 1. backend must be running (from billbox/subscription-service):
uvicorn app.main:app --reload --port 8001

# 2. frontend
cd billbox/frontend
npm install        # first time only
npm run dev        # http://localhost:5173
```

Optional: copy `.env.example` to `.env` to point at a different backend (`VITE_API_URL`).
The backend only accepts browser requests from origins listed in `CORS_ORIGINS`
(default `http://localhost:5173`), so keep the dev server on port 5173.

## Pages

| URL | Page |
|---|---|
| `/login` | Demo login: find by email, or sign up with name + email |
| `/plans` | Plan cards with Subscribe |
| `/subscriptions` | Your subscriptions: status, dates, days left, reminder hint, Change plan, Cancel |
| `/billing` | Payment history |

## Files

```
src/
  main.jsx              start-up: router + user context around <App/>
  App.jsx               layout + routes; RequireUser sends logged-out visitors to /login
  api.js                all fetch calls + readable error messages
  UserContext.jsx       demo login state (localStorage) shared with every component
  format.js             ₹ and date helpers
  index.css             all styles (responsive)
  pages/                one file per page
  components/           small reusable pieces (cards, badge, loading, error...)
```
