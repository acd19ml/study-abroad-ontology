import { useEffect, useState } from "react";
import { BrowserRouter } from "react-router-dom";
import { Spin } from "antd";
import { api } from "./api";
import { LabelsProvider } from "./model/labels";
import { Login } from "./pages/Login";
import { Shell } from "./pages/Shell";

import type { Me } from "./pages/Shell";

export function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const load = () => api.GET("/api/me").then(({ data, response }) => setMe(response.ok ? (data as Me) : null));
  useEffect(() => { load(); }, []);
  if (me === undefined) return <Spin fullscreen />;
  if (me === null) return <Login onLoggedIn={load} />;
  const logout = async () => { await api.DELETE("/api/session"); setMe(null); };
  return (
    <LabelsProvider>
      <BrowserRouter><Shell me={me} logout={logout} /></BrowserRouter>
    </LabelsProvider>
  );
}
