// main.jsx — the starting point. Vite loads this from index.html.
// It puts <App /> into the <div id="root"> and wraps it with:
//   BrowserRouter -> lets us have pages with their own URLs (/plans, /billing...)
//   UserProvider  -> shares the logged-in user with every component
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";

import App from "./App.jsx";
import { UserProvider } from "./UserContext.jsx";
import "./index.css";

createRoot(document.getElementById("root")).render(
  // StrictMode: extra checks during development (it runs effects twice on purpose to find bugs)
  <StrictMode>
    <BrowserRouter>
      <UserProvider>
        <App />
      </UserProvider>
    </BrowserRouter>
  </StrictMode>,
);
