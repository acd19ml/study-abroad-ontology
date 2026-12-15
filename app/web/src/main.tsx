import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ConfigProvider } from "antd";
import zhCN from "antd/locale/zh_CN";
import { LabelsProvider } from "./components/model";
import { Shell } from "./pages/Shell";
import "./style.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ConfigProvider locale={zhCN}>
      <LabelsProvider>
        <Shell />
      </LabelsProvider>
    </ConfigProvider>
  </StrictMode>,
);
