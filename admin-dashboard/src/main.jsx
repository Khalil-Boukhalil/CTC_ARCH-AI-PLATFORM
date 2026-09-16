import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import App from "./App";
import "./styles.css";
// CTC-ARCH design-system alignment, loaded after the base stylesheet.
import "./ctc-arch-theme.css";
// Experimental administrator console layout (premium-admin-dashboard-v1).
import "./console.css";

createRoot(document.getElementById("root")).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
