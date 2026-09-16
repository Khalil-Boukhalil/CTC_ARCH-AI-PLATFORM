import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import App from "./App";
// CTC ARCH administrator console design system v2 (tokens, shell, components).
import "./console.css";

createRoot(document.getElementById("root")).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
