// jsdom 没有 matchMedia，antd 的响应式组件（表格、栅格）要用
window.matchMedia ??= ((query: string) => ({
  matches: false, media: query, onchange: null, addListener() {}, removeListener() {},
  addEventListener() {}, removeEventListener() {}, dispatchEvent: () => false,
})) as unknown as typeof window.matchMedia;

// jsdom 没有 ResizeObserver、DOMMatrixReadOnly，推理图（@xyflow/react）要用
globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
(globalThis as any).DOMMatrixReadOnly ??= class { m22 = 1; constructor() {} };
(SVGElement.prototype as any).getBBox ??= () => ({ x: 0, y: 0, width: 0, height: 0 });
