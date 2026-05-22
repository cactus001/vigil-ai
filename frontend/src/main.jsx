import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import VigilDashboard from "./VigilDashboard.jsx";

createRoot(document.getElementById("root")).render(
  <StrictMode>
    <VigilDashboard />
  </StrictMode>
);
