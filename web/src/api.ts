// 接口客户端：类型由后端 OpenAPI 生成（npm run gen:api）。写请求浏览器会带 Origin，后端据此做同源检查。
import createClient from "openapi-fetch";
import type { paths } from "./gen/api";

export const api = createClient<paths>({ baseUrl: window.location.origin, fetch: (r) => globalThis.fetch(r) });
