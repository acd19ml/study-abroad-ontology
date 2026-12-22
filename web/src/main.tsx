import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ConfigProvider } from "antd";
import zhCN from "antd/es/locale/zh_CN";  // antd/locale 是 CommonJS，打包后取不到内容，组件会显示英文
import { App } from "./App";
import { theme } from "./theme";
import "./style.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode><ConfigProvider locale={zhCN} theme={theme}><App /></ConfigProvider></StrictMode>,
);
