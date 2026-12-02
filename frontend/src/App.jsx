// App.jsx — the page layout and the list of pages (routes).
//
//   /login          -> LoginPage           (anyone)
//   /plans          -> PlansPage           (logged in)
//   /subscriptions  -> SubscriptionsPage   (logged in)
//   /billing        -> BillingPage         (logged in)
//   anything else   -> redirect to /subscriptions
import { Navigate, Route, Routes } from "react-router-dom";

import Loading from "./components/Loading.jsx";
import NavBar from "./components/NavBar.jsx";
import BillingPage from "./pages/BillingPage.jsx";
import LoginPage from "./pages/LoginPage.jsx";
import PlansPage from "./pages/PlansPage.jsx";
import SubscriptionsPage from "./pages/SubscriptionsPage.jsx";
import { useUser } from "./UserContext.jsx";

// Wraps pages that need a user: not logged in -> send to /login instead.
function RequireUser({ children }) {
  const { user } = useUser();
  return user ? children : <Navigate to="/login" replace />;
}

export default function App() {
  const { checking } = useUser();

  // On page load we may still be looking up the saved user id; wait so we don't
  // flash the login page for someone who is actually logged in.
  if (checking) return <Loading text="Starting BillBox…" />;

  return (
    <>
      <NavBar />
      <main className="container">
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/plans" element={<RequireUser><PlansPage /></RequireUser>} />
          <Route path="/subscriptions" element={<RequireUser><SubscriptionsPage /></RequireUser>} />
          <Route path="/billing" element={<RequireUser><BillingPage /></RequireUser>} />
          <Route path="*" element={<Navigate to="/subscriptions" replace />} />
        </Routes>
      </main>
    </>
  );
}
