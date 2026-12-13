import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import App from "./App";
import KnowledgeTab from "./routes/KnowledgeTab";
import InboxTab from "./routes/InboxTab";
import MeetingTab from "./routes/MeetingTab";
import EvalTab from "./routes/EvalTab";
import MCPTab from "./routes/MCPTab";
import "./styles.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <BrowserRouter>
      <Routes>
        <Route element={<App />}>
          <Route index element={<Navigate to="/knowledge" replace />} />
          <Route path="knowledge" element={<KnowledgeTab />} />
          <Route path="inbox" element={<InboxTab />} />
          <Route path="meeting" element={<MeetingTab />} />
          <Route path="eval" element={<EvalTab />} />
          <Route path="mcp" element={<MCPTab />} />
        </Route>
      </Routes>
    </BrowserRouter>
  </React.StrictMode>
);