// 接口客户端：类型由后端 OpenAPI 生成（npm run gen:api）。写请求浏览器会带 Origin，后端据此做同源检查。
import createClient from "openapi-fetch";
import type { paths } from "./gen/api";

export const api = createClient<paths>({ baseUrl: window.location.origin, fetch: (r) => globalThis.fetch(r) });

/** 写请求（业务活动等）：返回 [是否成功, 返回体]。失败时返回体是拦截说明（kind、rule_id、message 等）。 */
export async function post<T = unknown>(path: string, body: unknown = {}): Promise<[boolean, T]> {
  const r = await fetch(new Request(new URL(path, window.location.origin), {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) }));
  return [r.ok, (await r.json().catch(() => ({}))) as T];
}

/** 读请求：失败时返回 null。 */
export async function get<T = unknown>(path: string): Promise<T | null> {
  const r = await fetch(new Request(new URL(path, window.location.origin)));
  return r.ok ? ((await r.json()) as T) : null;
}
