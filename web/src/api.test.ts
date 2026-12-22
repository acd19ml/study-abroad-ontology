// 提交层：连点只发一次；断网后再点沿用同一幂等键，服务器只执行一次；要核对版本的带 If-Match。
import { post } from "./api";

type Sent = { key: string | null; match: string | null };
let sent: Sent[] = [];
let reply: () => Promise<Response>;

beforeEach(() => {
  sent = [];
  vi.stubGlobal("fetch", (r: Request) => {
    sent.push({ key: r.headers.get("idempotency-key"), match: r.headers.get("if-match") });
    return reply();
  });
});
const ok = () => Promise.resolve(new Response("{}", { status: 200 }));

test("clicking twice sends once and both callers get the result", async () => {
  reply = ok;
  const got = await Promise.all([post("/api/a", { x: 1 }), post("/api/a", { x: 1 })]);
  expect(got.map(([done]) => done)).toEqual([true, true]);
  expect(sent.length).toBe(1);
  await post("/api/a", { x: 1 });
  expect(sent[1].key).not.toBe(sent[0].key); // 有了结果之后再提交，是新的一次
});

test("submitting again after a lost connection reuses the key", async () => {
  reply = () => Promise.reject(new TypeError("offline"));
  const [done, body] = await post<{ detail?: string }>("/api/a", { x: 2 });
  expect(done).toBe(false);
  expect(body.detail).toBeTruthy();
  reply = ok;
  await post("/api/a", { x: 2 });
  expect(sent[0].key).toBeTruthy();
  expect(sent[1].key).toBe(sent[0].key);
});

test("the version the page was showing goes along when given", async () => {
  reply = ok;
  await post("/api/a", { x: 3 }, 7);
  expect(sent[0].match).toBe("7");
});
