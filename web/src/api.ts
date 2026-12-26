// 接口客户端：类型由后端 OpenAPI 生成（npm run gen:api）。写请求浏览器会带 Origin，后端据此做同源检查。
import createClient from "openapi-fetch";
import type { paths } from "./gen/api";
import { refresh } from "./data";

export const api = createClient<paths>({ baseUrl: window.location.origin, fetch: (r) => globalThis.fetch(r) });

const inFlight = new Map<string, Promise<[boolean, unknown]>>();
const unanswered = new Map<string, string>(); // 断网没收到结果的提交 -> 它的幂等键

/** 写请求（业务活动等）：返回 [是否成功, 返回体]。失败时返回体是拦截说明（kind、rule_id、message 等）。
 *  成功后重新查询正在显示的数据。连点同一提交只发一次；断网后再提交沿用同一幂等键，服务器只执行一次。version：页面所显示的 row_version，数据已变时服务器拒绝。 */
export const post = <T = unknown>(path: string, body: unknown = {}, version?: number) => write<T>("POST", path, body, version);
/** 整个替换一项内容，其余同 post。 */
export const put = <T = unknown>(path: string, body: unknown = {}) => write<T>("PUT", path, body);

function write<T>(method: string, path: string, body: unknown, version?: number): Promise<[boolean, T]> {
  const text = JSON.stringify(body);
  const id = `${method} ${path} ${text}`;
  const running = inFlight.get(id);
  if (running) return running as Promise<[boolean, T]>;
  const key = unanswered.get(id) ?? crypto.randomUUID();
  const send = async (): Promise<[boolean, unknown]> => {
    try {
      const r = await fetch(new Request(new URL(path, window.location.origin), {
        method, body: text,
        headers: { "content-type": "application/json", "idempotency-key": key, ...(version == null ? {} : { "if-match": String(version) }) } }));
      unanswered.delete(id);
      const data = await r.json().catch(() => ({}));
      if (r.ok) void refresh();
      return [r.ok, data];
    } catch {
      unanswered.set(id, key);
      return [false, { kind: "network", detail: "没有连上服务器，请再试一次" }];
    } finally {
      inFlight.delete(id);
    }
  };
  const p = send();
  inFlight.set(id, p);
  return p as Promise<[boolean, T]>;
}

/** 上传文件：返回 [是否成功, 返回体]。vision：能否送看图的大模型。 */
export async function upload<T = unknown>(file: File, vision: boolean): Promise<[boolean, T]> {
  try {
    const r = await fetch(new Request(new URL(`/api/files?name=${encodeURIComponent(file.name)}&vision=${vision}`, window.location.origin), {
      method: "POST", headers: { "content-type": file.type || "application/octet-stream" }, body: file }));
    return [r.ok, (await r.json().catch(() => ({}))) as T];
  } catch {
    return [false, { kind: "network", detail: "没有连上服务器，请再试一次" } as T];
  }
}

/** 只读一次；页面显示的数据用 data.ts 的 useGet。失败时返回 null。 */
export async function get<T = unknown>(path: string): Promise<T | null> {
  const r = await fetch(new Request(new URL(path, window.location.origin)));
  return r.ok ? ((await r.json()) as T) : null;
}
