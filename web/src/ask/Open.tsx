// 对话中的对象“在页面中打开”（US-1805-AC1）：平台只给出对象和实例，由 /open 页面决定去哪个业务页面。
// 开新标签页，不离开正在看的对话。
export function openPath(type: unknown, id: unknown): string | null {
  return type && id ? `/open?${new URLSearchParams({ type: String(type), id: String(id) })}` : null;
}

/** 引用的值能打开的地址：对象打开它的页面，页面打开自己；地址中要先选定对象的打不开。 */
export function openValue(v: unknown): string | null {
  const o = (v ?? {}) as Record<string, unknown>, to = o["地址"];
  return typeof to === "string" && to.startsWith("/") && !to.includes(":") ? to : openPath(o["类型"], o.id);
}

export function OpenLink({ type, id, children }: { type: unknown; id: unknown; children?: string }) {
  return <Go to={openPath(type, id)}>{children}</Go>;
}

export function Go({ to, children }: { to: string | null; children?: string }) {
  return to && <a className="ask-open" href={to} target="_blank" rel="noreferrer" title="在页面中打开" aria-label={children ? undefined : "在页面中打开"}
    onClick={(e) => e.stopPropagation()}>{children ?? "↗"}</a>;
}
