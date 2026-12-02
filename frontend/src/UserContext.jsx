// UserContext.jsx — remembers who is "logged in" and shares it with every component.
//
// ⚠️ DEMO LOGIN ONLY — NOT real authentication. We just store the user's id in the
// browser's localStorage. Anyone who knows an email can "log in" as that person.
// Real apps use passwords / magic links / OAuth and a server-side session or token.
//
// "Context" = a way to give data to ANY component without passing it down as props
// through every level. Components read it with the useUser() hook below.

import { createContext, useContext, useEffect, useState } from "react";
import { api } from "./api.js";

const STORAGE_KEY = "billbox_user_id";
const UserContext = createContext(null);

export function UserProvider({ children }) {
  const [user, setUser] = useState(null);       // the logged-in user object, or null
  const [checking, setChecking] = useState(true); // true while we look up a saved id on page load

  // Runs ONCE when the app starts (empty [] = "no dependencies, don't re-run").
  // If an id was saved earlier, load that user so a page refresh keeps you logged in.
  useEffect(() => {
    const savedId = localStorage.getItem(STORAGE_KEY);
    if (!savedId) {
      setChecking(false);
      return;
    }
    api
      .getUser(savedId)
      .then(setUser)
      .catch(() => localStorage.removeItem(STORAGE_KEY)) // user deleted / DB reset -> forget the id
      .finally(() => setChecking(false));
  }, []);

  function login(userFromApi) {
    localStorage.setItem(STORAGE_KEY, String(userFromApi.id));
    setUser(userFromApi);
  }

  function logout() {
    localStorage.removeItem(STORAGE_KEY);
    setUser(null);
  }

  return <UserContext.Provider value={{ user, checking, login, logout }}>{children}</UserContext.Provider>;
}

// Any component: const { user, login, logout } = useUser();
export function useUser() {
  return useContext(UserContext);
}
