// 侧边栏图标（画板“R1”各页），20×20 线条，颜色随 .nav-icon。
import type { ReactNode } from "react";

const PATHS: Record<string, ReactNode> = {
  "/": <path d="M3 12h4l1.5 2h3L13 12h4M3 12l2-7h10l2 7v4H3z" />,
  "/students": <><circle cx="10" cy="7" r="3" /><path d="M4 17c1-3 3.5-4.5 6-4.5s5 1.5 6 4.5" /></>,
  "/programs": <><rect x="3" y="4" width="4" height="12" rx="1" /><rect x="8" y="4" width="4" height="12" rx="1" /><path d="M13.5 5.2l3-.8 2.6 10.6-3 .8z" /></>,
  "/ask": <path d="M10 3l1.6 4.4L16 9l-4.4 1.6L10 15l-1.6-4.4L4 9l4.4-1.6z" />,
  "/feedback": <path d="M4 4h12v9H9l-3 3v-3H4zM7.5 8.5h5" />,
  "/site-issues": <><path d="M4 3h8l4 4v10H4z" /><path d="M10 8.5v3.5M10 14.2v.3" /></>,
  "/observe": <path d="M3 15l4-5 3 3 3-6 4 8M3 17h14" />,
};
export const NavIcon = ({ to }: { to: string }) => <svg className="nav-icon" viewBox="0 0 20 20" aria-hidden>{PATHS[to]}</svg>;
/** 人名前的圆形头像，取第一个字。 */
export const Avatar = ({ name }: { name: string }) => <i className="avatar" aria-hidden data-initial={name[0]} />;
