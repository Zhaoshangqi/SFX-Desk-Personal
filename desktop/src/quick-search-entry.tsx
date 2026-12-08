import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { createRoot } from "react-dom/client";
import QuickSearch from "./QuickSearch";
import { desktopApi } from "./lib/backend";
import "./styles/tokens.css";
import "./styles/quick-search.css";

const root = document.getElementById("root");
if (!root) throw new Error("Quick search root is missing");

createRoot(root).render(<QuickSearch api={desktopApi} windowControls={{
  shortcut: () => invoke("quick_search_shortcut_status"),
  hide: () => invoke("hide_quick_search"),
  onHidden: (notify) => listen("quick-search-hidden", notify, { target: "quick-search" }),
}} />);
