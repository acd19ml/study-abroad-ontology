// 数据层（前端架构第 4 节）：从后端取得的数据都经 useGet，提交成功、收到变化通知、重新连接、切回窗口时重新查询正在显示的数据。
// 刷新只换显示的数据；正在填写的内容由各表单自己保存，不受影响。
import { useEffect } from "react";
import { QueryClient, useQueries, useQuery } from "@tanstack/react-query";

export const client = new QueryClient({ defaultOptions: { queries: { retry: false, networkMode: "always" } } });

/** 重新查询正在显示的数据；没在显示的等再次显示时查询。 */
export const refresh = () => client.invalidateQueries();

const ME = "/api/me";
/** 登录失效：回到登录页，并清掉上一个人的数据。 */
export function signedOut() {
  client.setQueryData([ME], null);
  client.removeQueries({ predicate: (q) => q.queryKey[0] !== ME });
}

async function read(path: string): Promise<unknown> {
  const r = await fetch(new Request(new URL(path, window.location.origin)));
  if (r.status >= 500) throw new Error(`HTTP ${r.status}`); // 已显示的数据照常保留
  if (r.status === 401 && path !== ME) signedOut();
  if (r.status === 403) {
    const why = (await r.json().catch(() => null)) as Closed | null;
    if (why?.kind === "closed") client.setQueryData(["closed", path], why);
  }
  return r.ok ? r.json() : null;
}

export type Closed = { kind: string; name: string | null; detail: string };
/** 取不到（useGet 为 null）时，是不是因为已经停用：后端给出的名称和说明。 */
export const useClosed = (path: string) =>
  useQuery({ queryKey: ["closed", path], queryFn: () => null, enabled: false } as never, client).data as Closed | null | undefined;

const FALLBACK = 15_000; // 等结果时收不到通知（如 Redis 停用）的替代：每 15 秒查一次
type Options<T> = {
  /** 数据到这个程度就不用再等；没到时按 FALLBACK 重查。 */
  until?: (data: T) => boolean;
  /** 换了条件后，新数据到之前先显示原来的。 */
  keep?: boolean;
};
const options = <T,>(path: string | null, { until, keep }: Options<T> = {}) => ({
  queryKey: [path], queryFn: () => read(path!) as Promise<T | null>, enabled: path !== null,
  placeholderData: keep ? (old: T | null | undefined) => old : undefined,
  refetchInterval: until ? (q: { state: { data?: T | null } }) => (q.state.data && !until(q.state.data) ? FALLBACK : false as const) : undefined,
});
const value = <T,>(q: { data?: T | null; isError: boolean }) => (q.data === undefined && q.isError ? null : q.data);

/** 查询一个地址：undefined 表示还没取到，null 表示取不到（不存在、没有权限或出错）。path 为 null 时不查。 */
export function useGet<T>(path: string | null, o?: Options<T>): T | null | undefined {
  return value(useQuery(options<T>(path, o) as never, client) as { data?: T | null; isError: boolean });
}

export function useGets<T>(paths: string[]): (T | null | undefined)[] {
  return (useQueries({ queries: paths.map((p) => options<T>(p)) as never[] }, client) as { data?: T | null; isError: boolean }[]).map(value);
}

const SOON = 300, APART = 3000; // 一次操作会带来几条通知，合并后再查；成批变化时最多 3 秒查一次
const RECONNECT = 30_000;

/** 接收变化通知（/api/changes）：只说明有变化，内容由页面重新查询。整个应用一个连接。 */
export function useChanges() {
  useEffect(() => {
    let source: EventSource, timer: ReturnType<typeof setTimeout> | undefined, again: ReturnType<typeof setTimeout>, last = 0, opened = false;
    const later = () => {
      timer ??= setTimeout(() => { timer = undefined; last = Date.now(); refresh(); }, Math.max(SOON, last + APART - Date.now()));
    };
    const connect = () => {
      source = new EventSource("/api/changes");
      source.onopen = () => { if (opened) later(); opened = true; }; // 断开期间可能有变化
      source.addEventListener("change", later);
      source.onerror = () => { // 短暂断开由浏览器自动重连；服务器拒绝的隔一会儿再试
        if (source.readyState === EventSource.CLOSED) again = setTimeout(connect, RECONNECT);
      };
    };
    connect();
    return () => { source.close(); clearTimeout(timer); clearTimeout(again); };
  }, []);
}
