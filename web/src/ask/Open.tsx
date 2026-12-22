// 对话中的对象“在页面中打开”（US-1805-AC1）：平台只给出对象和实例，由 /open 页面决定去哪个业务页面。
// 开新标签页，不离开正在看的对话。
export function openPath(type: unknown, id: unknown): string | null {
  return type && id ? `/open?${new URLSearchParams({ type: String(type), id: String(id) })}` : null;
}

export function OpenLink({ type, id, children }: { type: unknown; id: unknown; children?: string }) {
  const to = openPath(type, id);
  return to && <a className="ask-open" href={to} target="_blank" rel="noreferrer" title="在页面中打开" aria-label={children ? undefined : "在页面中打开"}
    onClick={(e) => e.stopPropagation()}>{children ?? "↗"}</a>;
}
