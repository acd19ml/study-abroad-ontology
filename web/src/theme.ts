// 主题：在 Ant Design 上调整颜色、字号、圆角和间距（docs/ux/conventions.md 第 3 节）。数值取自发布 1 的画板；其余样式和颜色变量在 style.css。
import type { ThemeConfig } from "antd";

export const theme: ThemeConfig = {
  token: {
    fontFamily: `-apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", "HarmonyOS Sans SC", "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif`,
    fontSize: 13, fontSizeSM: 12, controlHeight: 30, controlHeightSM: 24, borderRadius: 8, borderRadiusLG: 12, borderRadiusSM: 6,
    colorPrimary: "#0a64d6", colorLink: "#0a64d6", colorText: "#1d1d1f", colorTextSecondary: "#6e6e73", colorTextDescription: "#6e6e73",
    colorBorder: "#d2d2d7", colorBorderSecondary: "#f0f0f3", colorSuccess: "#1d6b2a", colorWarning: "#8a4b00", colorError: "#a1150c",
    // 深色的状态色推不出干净的浅底，直接给定
    colorSuccessBg: "#e5f4e8", colorSuccessBorder: "#bfe3c6", colorWarningBg: "#fff6e5", colorWarningBorder: "#f5dcb0", colorErrorBg: "#fdecea", colorErrorBorder: "#f5c6c1",
    colorInfoBg: "#e3eefc", colorInfoBorder: "#c9dcf6",
  },
  components: {
    Table: { headerBg: "transparent", headerColor: "#6e6e73", headerSplitColor: "transparent", cellPaddingBlockSM: 10, cellPaddingInlineSM: 16,
      cellFontSizeSM: 13, rowHoverBg: "#fafafc", borderColor: "#f0f0f3" },
    Menu: { itemBg: "transparent", itemColor: "#1d1d1f", itemHoverBg: "rgb(0 0 0 / .04)", itemSelectedBg: "rgb(0 0 0 / .08)", itemSelectedColor: "#1d1d1f",
      itemHeight: 32, itemBorderRadius: 8, itemMarginInline: 0, itemMarginBlock: 2 },
    Segmented: { trackBg: "rgb(0 0 0 / .05)", itemSelectedBg: "#ffffff", itemColor: "#3a3a3c" },
    Button: { primaryShadow: "none", defaultShadow: "none" },
  },
};
