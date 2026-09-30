import { BrowserRouter, Route, Routes } from "react-router-dom";
import { AppLayout } from "./components/layout/AppLayout";
import { AddKnowledgeSourcePage } from "./pages/AddKnowledgeSourcePage";
import { AnalysesPage } from "./pages/AnalysesPage";
import { AnalysisPage } from "./pages/AnalysisPage";
import { DashboardPage } from "./pages/DashboardPage";
import { HistoryPage } from "./pages/HistoryPage";
import { KnowledgeBasePage } from "./pages/KnowledgeBasePage";
import { KnowledgeSourcePage } from "./pages/KnowledgeSourcePage";
import { NewAnalysisPage } from "./pages/NewAnalysisPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { RagDebugPage } from "./pages/RagDebugPage";
import { RequirementPage } from "./pages/RequirementPage";
import { RequirementsPage } from "./pages/RequirementsPage";

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<AppLayout />}>
          <Route index element={<DashboardPage />} />
          <Route path="kb" element={<KnowledgeBasePage />} />
          <Route path="kb/new" element={<AddKnowledgeSourcePage />} />
          <Route path="kb/:documentId" element={<KnowledgeSourcePage />} />
          <Route path="requirements" element={<RequirementsPage />} />
          <Route path="requirements/:rowId" element={<RequirementPage />} />
          <Route path="analyses" element={<AnalysesPage />} />
          <Route path="analyses/new" element={<NewAnalysisPage />} />
          <Route path="analyses/:analysisId" element={<AnalysisPage />} />
          <Route path="history" element={<HistoryPage />} />
          <Route path="debug/rag" element={<RagDebugPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
