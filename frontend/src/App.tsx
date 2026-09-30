import { BrowserRouter, Route, Routes } from "react-router-dom";
import { AppLayout } from "./components/layout/AppLayout";
import { AddKnowledgeSourcePage } from "./pages/AddKnowledgeSourcePage";
import { DashboardPage } from "./pages/DashboardPage";
import { KnowledgeBasePage } from "./pages/KnowledgeBasePage";
import { KnowledgeSourcePage } from "./pages/KnowledgeSourcePage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { RagDebugPage } from "./pages/RagDebugPage";

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<AppLayout />}>
          <Route index element={<DashboardPage />} />
          <Route path="kb" element={<KnowledgeBasePage />} />
          <Route path="kb/new" element={<AddKnowledgeSourcePage />} />
          <Route path="kb/:documentId" element={<KnowledgeSourcePage />} />
          <Route path="debug/rag" element={<RagDebugPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
