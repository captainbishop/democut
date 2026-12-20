import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import App from "./App";
import { StudioSkeletonHost } from "./components/motion/Skeleton";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
    <StudioSkeletonHost />
  </StrictMode>
);
