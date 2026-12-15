import React from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import ClassicAuditApp from "./components/ClassicAuditApp";
import { AuthProvider } from "./ux/AuthContext";
import { ThemeProvider } from "./ux/ThemeContext";
import { ControlRoom } from "./ux/pages/ControlRoom";
import { HelpPage } from "./ux/pages/HelpPage";
import { LoginPage } from "./ux/pages/LoginPage";
import { StateWorkspace } from "./ux/pages/StateWorkspace";

export function App(): React.ReactElement {
  return (
    <ThemeProvider>
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/" element={<ControlRoom />} />
            <Route path="/login" element={<LoginPage />} />
            <Route path="/state/:code" element={<StateWorkspace />} />
            <Route path="/help" element={<HelpPage />} />
            <Route path="/audit" element={<ClassicAuditApp />} />
            <Route path="/workflow" element={<ClassicAuditApp />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </ThemeProvider>
  );
}

export default App;
