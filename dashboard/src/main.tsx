import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import App from "./App";
import Overview from "./routes/Overview";
import KnowledgeTab from "./routes/KnowledgeTab";
import InboxTab from "./routes/InboxTab";
import MeetingTab from "./routes/MeetingTab";
import EvalTab from "./routes/EvalTab";
import Settings from "./routes/Settings";
import "./styles.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode><BrowserRouter><Routes>
    <Route element={<App />}>
      <Route index element={<Navigate to="/overview" replace />} />
      <Route path="overview" element={<Overview />} />
      <Route path="knowledge" element={<KnowledgeTab />} />
      <Route path="inbox" element={<InboxTab />} />
      <Route path="meeting" element={<MeetingTab />} />
      <Route path="eval" element={<EvalTab />} />
      <Route path="settings" element={<Settings />} />
      <Route path="*" element={<Navigate to="/overview" replace />} />
    </Route>
  </Routes></BrowserRouter></React.StrictMode>,
);
