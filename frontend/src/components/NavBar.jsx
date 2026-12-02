// NavBar.jsx — the top bar: logo, page links and the logged-in user.
// NavLink is like <a>, but React Router switches pages without reloading,
// and adds class "active" to the link of the current page.
import { NavLink, useNavigate } from "react-router-dom";
import { useUser } from "../UserContext.jsx";

export default function NavBar() {
  const { user, logout } = useUser();
  const navigate = useNavigate();

  function handleLogout() {
    logout();
    navigate("/login");
  }

  return (
    <header className="navbar">
      <div className="container navbar-inner">
        <span className="brand">BillBox</span>
        {user && (
          <>
            <nav className="nav-links">
              <NavLink to="/plans">Plans</NavLink>
              <NavLink to="/subscriptions">My subscriptions</NavLink>
              <NavLink to="/billing">Billing</NavLink>
            </nav>
            <div className="nav-user">
              <span title={user.email}>{user.name}</span>
              <button className="btn btn-small btn-ghost" onClick={handleLogout}>
                Log out
              </button>
            </div>
          </>
        )}
      </div>
    </header>
  );
}
