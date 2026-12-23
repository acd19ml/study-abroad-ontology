import { BrowserRouter } from "react-router-dom";
import { Spin } from "antd";
import { api } from "./api";
import { refresh, signedOut, useGet } from "./data";
import { LabelsProvider } from "./model/labels";
import { Login } from "./pages/Login";
import { Shell } from "./pages/Shell";

import type { Me } from "./pages/Shell";

export function App() {
  const me = useGet<Me>("/api/me");
  if (me === undefined) return <Spin fullscreen />;
  if (me === null) return <Login onLoggedIn={refresh} />;
  const logout = async () => { await api.DELETE("/api/session"); signedOut(); };
  return (
    <LabelsProvider>
      <BrowserRouter><Shell me={me} logout={logout} /></BrowserRouter>
    </LabelsProvider>
  );
}
