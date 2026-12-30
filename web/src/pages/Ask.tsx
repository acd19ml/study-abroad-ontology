// 问 AI（PRD F8；模块设计 ask_ai.md；回答协议 ask-ai-answer.md）。三栏：会话列表、对话、推理侧栏（画板 8）。
// 从对象页面进入时带 ?focus=对象编号:实例ID&name=名称，新建以它为焦点的会话。
// 断线后带着最后收到的编号接着接收；失败的最后一问可以继续或重新回答（ask-ai-run.md 第 3、4 节）。
import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Alert, Button, Card, Empty, Input, Popconfirm, Select, Space, Tag, Typography } from "antd";
import { get, post } from "../api";
import { refresh, useGet } from "../data";
import { Answer, narrowedText, ObjectRef, Process, type Instance, type Narrowed, type Part, type Step } from "../ask/Answer";
import { Inspector, stepsOf, type Focus, type GraphData, type SavedStep } from "../ask/Inspector";
import { readEvents } from "../ask/stream";
import { Compacted, Failed, MeterLine, Notice, Working, type Failure, type Meter, type Reconnect, type Retry } from "../ask/Live";
import { AnswerFooter } from "../ask/Feedback";
import { COMPONENTS } from "../components";

type Conv = { id: string; title: string | null; updated_at: string };
type Message = { id: string; question: string; status: string; parts: Part[]; focus: Instance[] | null; filters?: { component: string; filters: Record<string, unknown> } | null; failed_step?: string | null; failure?: Failure | null;
  queued?: string | null; compacting?: boolean; retry?: Retry | null;
  run_id?: string | null; marked_wrong?: boolean; expired?: boolean; steps?: (Step | SavedStep)[]; graph?: GraphData | null;
  thinking?: Record<number, string>; writing?: boolean };  // 生成中：各步的思考内容；正在写回答
// 侧栏看哪一问：key 为消息 ID，生成中为 "live"；follow 表示跟随最新一问（手动切换后不再跳转，Q-134）
type Side = { key: string; tab: string; focus: Focus; follow: boolean };

const LONGEST = 20_000;  // 每一问的字数上限
type Extra = { meter?: Meter; compacting?: boolean; compactions?: { id: string; until: number }[] };
const RECONNECT = 6;  // 连续这么多次没有连上就停下，由用户重新连接

const json = (method: string, path: string, body?: unknown, key?: string, signal?: AbortSignal) => fetch(new Request(new URL(path, window.location.origin), {
  method, signal, headers: { "content-type": "application/json", ...(key ? { "idempotency-key": key } : {}) }, body: body === undefined ? undefined : JSON.stringify(body) }));

export function Ask() {
  const { cid } = useParams();
  const [search] = useSearchParams();
  const nav = useNavigate();
  const convs = useGet<{ conversations: Conv[] }>("/api/conversations")?.conversations ?? [];
  const [messages, setMessages] = useState<Message[]>([]);
  const [focus, setFocus] = useState<Instance[]>([]);
  const [question, setQuestion] = useState("");
  const [find, setFind] = useState("");
  const [live, setLive] = useState<Message | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [extra, setExtra] = useState<Extra>({});
  const [narrowed, setNarrowed] = useState<Narrowed | null>(null);  // 最后一次回答中改过的筛选，随下一问带上
  const [net, setNet] = useState<Reconnect | null>(null);
  const reading = useRef<AbortController | null>(null);  // 正在接收的回答；换会话时停止接收，回答照常在后台生成
  const liveRef = useRef<Message | null>(null);
  const started = useRef(false);  // 从对象页面进入只建一个会话（开发模式下效果会跑两次）
  const [side, setSide] = useState<Side | null>(null);
  const sideRef = useRef<Side | null>(null);
  const closed = useRef(new Set<string>());  // 生成中被关掉侧栏的问，不再自动弹出（US-1803-AC7）
  const showSide = (v: Side | null) => { sideRef.current = v; setSide(v); };

  // 打开会话和发问时滚到最下面；生成过程中不滚，不打断正在看的位置（conventions 2.2）
  const thread = useRef<HTMLDivElement>(null);
  const [toEnd, setToEnd] = useState(0);
  useEffect(() => { if (thread.current) thread.current.scrollTop = thread.current.scrollHeight; }, [toEnd]);

  const names: Record<string, string> = Object.fromEntries(
    [...focus, ...messages.flatMap((m) => m.focus ?? [])].filter((f) => f.名称).map((f) => [f.id, f.名称!]));

  // 对话保持回答当时的数据，不随变化通知刷新（前端架构第 3 节）
  const loadMessages = (id: string) => get<{ focus: Instance[] | null; messages: Message[] } & Extra>(`/api/conversations/${id}/messages`)
    .then((d) => {
      const all = d?.messages ?? [], last = all.at(-1);
      setMessages(last?.status === "generating" ? all.slice(0, -1) : all);
      setFocus(d?.focus ?? []);
      setExtra({ meter: d?.meter, compacting: d?.compacting, compactions: d?.compactions });
      return last?.status === "generating" ? last : null;
    });

  useEffect(() => {
    const f = search.get("focus");
    if (!cid && f && !started.current) {
      started.current = true;
      const [type, id] = [f.slice(0, f.lastIndexOf(":")), f.slice(f.lastIndexOf(":") + 1)];
      const inst: Instance = { 类型: type, id, ...(search.get("name") ? { 名称: search.get("name")! } : {}) };
      post<{ id: string }>("/api/conversations", { focus: [inst] }).then(([ok, d]) => ok && nav(`/ask/${d.id}`, { replace: true }));
    }
  }, []);
  useEffect(() => {
    setLive(null); setNotice(null); setNet(null); setExtra({}); setNarrowed(null); showSide(null);
    if (!cid) { setMessages([]); setFocus([]); return; }
    let left = false;
    void loadMessages(cid).then((m) => {
      if (left) return;
      setToEnd((n) => n + 1);
      if (!m) return;
      begin({ ...m, parts: [], steps: m.steps ?? [] });  // 打开时还在生成：从头接收这一问的事件
      void follow(cid, null);
    });
    return () => { left = true; reading.current?.abort(); };
  }, [cid]);

  const saveFocus = async (f: Instance[]) => {
    setFocus(f);
    if (cid) await json("PUT", `/api/conversations/${cid}/focus`, { focus: f.length ? f : null });
  };

  // 答完后在后台压缩较早的对话：压缩完再读一次，会话中才显示出来
  useEffect(() => {
    if (!cid || !extra.compacting || live) return;
    const t = setTimeout(() => void loadMessages(cid), 3000);
    return () => clearTimeout(t);
  }, [cid, extra, live]);

  const begin = (m: Message) => { liveRef.current = m; setLive(m); };
  const update = (fn: (m: Message) => Message) => {
    liveRef.current = fn(liveRef.current!);
    setLive(liveRef.current);
  };

  const onEvent = (kind: string, d: any) => {
    if (d.message && liveRef.current!.id !== d.message) update((m) => ({ ...m, id: d.message }));
    if (kind === "queued") return update((m) => ({ ...m, queued: d.at }));
    if (kind === "retry") return update((m) => ({ ...m, queued: null, retry: d }));
    if (kind === "compacting") return update((m) => ({ ...m, compacting: true }));
    if (liveRef.current!.queued || liveRef.current!.retry || liveRef.current!.compacting) update((m) => ({ ...m, queued: null, retry: null, compacting: false }));
    if (kind === "reset") return update((m) => ({ ...m, parts: m.parts.slice(0, d.parts) }));
    if (kind === "resume") return update((m) => ({ ...m, parts: [...d.parts, ...m.parts.slice(d.parts.length)], steps: (m.steps ?? []).filter((s) => s.step <= d.steps) }));
    if (kind === "restart") return update((m) => ({ ...m, steps: [], graph: null, thinking: {} }));
    if (kind === "step") {
      update((m) => {
        const g = m.graph ?? { nodes: [], edges: [] };
        const graph = d.status === "done" ? { nodes: [...g.nodes, ...(d.nodes ?? [])], edges: [...g.edges, ...(d.edges ?? [])] } : g;
        return { ...m, id: d.message, steps: [...(m.steps ?? []), d], graph };
      });
      // 第一个图节点出现时自动弹出；不调用工具的回答不弹出；这一问被关掉的不再弹出
      const cur = sideRef.current;
      if (d.status === "done" && (d.nodes ?? []).length > 0 && !closed.current.has(d.message) && (!cur || cur.follow) && cur?.key !== "live")
        showSide({ key: "live", tab: cur?.tab ?? "reason", focus: null, follow: true });
    }
    else if (kind === "thinking") update((m) => ({ ...m, writing: false, thinking: { ...m.thinking, [d.step]: [...(m.thinking?.[d.step] ?? "")].slice(0, d.at).join("") + d.text } }));
    else if (kind === "table") update((m) => {
      const at = m.parts.findIndex((p) => p.type === "table" && p.table === d.table);
      if (at < 0) return { ...m, parts: [...m.parts, d] };
      const parts = [...m.parts];
      const old = parts[at] as Extract<Part, { type: "table" }>;
      parts[at] = { ...old, rows: [...old.rows, ...d.rows] };  // 之后的结果只追加新行
      return { ...m, parts };
    });
    else if (kind === "card" || kind === "component" || kind === "choices" || kind === "text") update((m) => ({ ...m, id: d.message, writing: kind === "text" || m.writing, parts: [...m.parts, d] }));
    else if (kind === "end") update((m) => ({ ...m, status: d.status, failure: d.failure ?? null }));
  };

  const send = async (q: string) => {
    let id = cid;
    if (!id) {
      const [ok, d] = await post<{ id: string }>("/api/conversations", { focus: focus.length ? focus : null });
      if (!ok) return;
      id = d.id;
    }
    setNotice(null);
    const filters = narrowed && { component: narrowed.name, filters: named(narrowed) };
    begin({ id: "", question: q, status: "generating", parts: [], focus, filters, steps: [] });
    setToEnd((n) => n + 1);
    setQuestion("");
    const r = await json("POST", `/api/conversations/${id}/messages`,
      { question: q, focus: focus.length ? focus : null, filters: narrowed && { part: narrowed.part, values: narrowed.values }, idempotency_key: crypto.randomUUID() });
    if (r.ok) setNarrowed(null);
    if (!r.ok) {
      const d = await r.json().catch(() => ({}));
      setLive(null);
      setQuestion(q);
      return setNotice(r.status === 503 ? "问 AI 还没配置大模型" : r.status === 409 && d.kind !== "focus" ? "上一问还在生成，先停止再发问" : d.detail ?? "发问失败");
    }
    await follow(id, r);
  };

  /** 接收回答直到结束。断线时保留已显示的内容，连上后从断开处接着显示。first 为空：直接从头取。 */
  const follow = async (id: string, first: Response | null) => {
    reading.current?.abort();
    const ctl = (reading.current = new AbortController()), gone = () => ctl.signal.aborted;
    let after = 0, n = 0;
    for (let r = first; ;) {
      try {
        r ??= await json("GET", `/api/conversations/${id}/messages/${liveRef.current!.id}/events?after=${after}`, undefined, undefined, ctl.signal);
        if (r.status === 503) n = 0;  // 服务在，只是不能接着显示：等它答完
        if (!r.ok) throw new Error("没有连上");
        await readEvents(r, (kind, d, at) => { if (gone()) return; n = 0; after = at; setNet(null); onEvent(kind, d); });
        break;
      } catch {
        if (gone()) return;
        if (!liveRef.current!.id) break;  // 还没有收到编号，不知道接哪一问：重新读取会话
        n++;
        const lost = n > RECONNECT, wait = Math.min(2 ** (n - 1), 8);
        await new Promise<void>((now) => { setNet({ n, wait, lost, now }); if (!lost) setTimeout(now, wait * 1000); });
        if (gone()) return;
        if (lost) n = 0;
        r = null;
      }
    }
    if (gone()) return;
    setNet(null);
    const going = await loadMessages(id);
    if (gone()) return;
    if (going && !liveRef.current!.id) { begin({ ...going, parts: [] }); return follow(id, null); }
    const liveId = liveRef.current?.id;
    if (sideRef.current?.key === "live" && liveId) showSide({ ...sideRef.current, key: liveId });
    setLive(null);
    void refresh();
    if (id !== cid) nav(`/ask/${id}`);
  };

  /** 继续：保留已完成的步骤和内容，从没有完成的一步接着做。重新回答：从头做，新的内容到达时替换原来的。 */
  const act = async (m: Message, action: "resume" | "rerun") => {
    setNotice(null);
    const r = await json("POST", `/api/conversations/${cid}/messages/${m.id}/${action}`, undefined, crypto.randomUUID());
    if (!r.ok) { setNotice((await r.json().catch(() => ({}))).detail ?? "没有执行"); void loadMessages(cid!); return; }
    setMessages((ms) => ms.filter((x) => x.id !== m.id));
    begin({ ...m, status: "generating", failure: null, ...(action === "rerun" ? { steps: [], graph: null } : {}) });
    await follow(cid!, r);
  };

  const keyOf = (m: Message) => (live && m === live ? "live" : m.id);
  const openSide = (key: string, tab: string, f: Focus) => showSide({ key, tab, focus: f, follow: key === "live" });
  const closeSide = () => {
    if (sideRef.current?.key === "live" && liveRef.current?.id) closed.current.add(liveRef.current.id);
    showSide(null);
  };
  const sideMsg = side ? (side.key === "live" ? live : messages.find((m) => m.id === side.key)) ?? null : null;

  const stop = () => { if (cid && live?.id) json("POST", `/api/conversations/${cid}/messages/${live.id}/stop`); };
  const hide = async (id: string) => { await json("DELETE", `/api/conversations/${id}`); void refresh(); if (id === cid) nav("/ask"); };
  const over = question.length - LONGEST;
  const submit = () => { if (question.trim() && over <= 0 && !generating) void send(question.trim()); };
  const generating = live?.status === "generating";

  const title = convs.find((c) => c.id === cid)?.title ?? (cid ? "未提问的会话" : "新会话");
  const all = [...messages, ...(live ? [live] : [])];
  const last = extra.compactions?.at(-1);  // 只显示最新一次：它包含以前压缩过的
  const compacted = last && messages.length ? { id: last.id, at: messages[Math.min(last.until, messages.length) - 1]?.id, count: last.until } : null;

  return (
    <div className="ask">
      <nav className="ask-list" aria-label="会话">
        <div style={{ display: "flex", gap: 6, marginBottom: 8 }}>
          <Input allowClear size="small" placeholder="搜索会话" value={find} onChange={(e) => setFind(e.target.value)} />
          <Button size="small" aria-label="新会话" title="新会话" onClick={() => nav("/ask")}>＋</Button>
        </div>
        {convs.length === 0 && <Typography.Text type="secondary">还没有会话</Typography.Text>}
        {periods(convs.filter((c) => (c.title ?? "").includes(find.trim()))).map(([name, list]) => (
          <div key={name}>
            <Typography.Text type="secondary" style={{ fontSize: 12, padding: "8px 8px 4px", display: "block" }}>{name}</Typography.Text>
            {list.map((c) => (
              <div key={c.id} className={`ask-item${c.id === cid ? " ask-conv-active" : ""}`}>
                <a onClick={() => nav(`/ask/${c.id}`)}>{c.title ?? "（未提问）"}</a>
                <Popconfirm title="删除这个会话？" description="只从你的列表中去掉；运行记录会保留，标为“顾问已删除”。" okText="删除" cancelText="取消" onConfirm={() => hide(c.id)}>
                  <Button size="small" type="text" aria-label={`删除 ${c.title ?? "未提问的会话"}`}>×</Button></Popconfirm>
              </div>))}
          </div>))}
      </nav>
      <div className="ask-main">
        <header className="page-head"><Typography.Title level={5} ellipsis style={{ margin: 0 }}>{title}</Typography.Title></header>
        <div className="ask-thread" ref={thread}>
          {all.length === 0 && <Empty description="问规则、问某个学生或申请的现状" />}
          {all.map((m, k) => [
            <div key={`${m.id || k}-q`} className="ask-asked">
              <strong className="ask-question">{m.question}</strong>
              {(m.focus ?? []).length > 0 && <Space size={4} wrap>{m.focus!.map((f) => <Tag key={f.id}><ObjectRef o={f} names={names} /></Tag>)}</Space>}
              {m.filters && <Tag>按屏幕上的范围：{m.filters.component} · {narrowedText(m.filters.filters)}</Tag>}
            </div>,
            <div key={`${m.id || k}-a`} className="ask-answer">
              <Answer components={COMPONENTS} parts={m.parts} steps={stepsOf(m.steps)} nodes={m.graph?.nodes} status={m.status}
                names={names} chosen={focus.map((f) => f.id)}
                onNarrow={m !== live && k === all.length - 1 ? setNarrowed : undefined}
                onChoose={(i) => { saveFocus([i]); setQuestion((q) => q || m.question); }}
                onCite={(para, n) => openSide(keyOf(m), "basis", { para, n })} />
              {m === live ? generating && !net?.lost && <Working steps={stepsOf(m.steps, m.thinking)} writing={m.writing} nodes={m.graph?.nodes} parts={m.parts} names={names}
                  queued={m.queued} compacting={m.compacting} retry={m.retry} net={net} onOpen={() => openSide("live", "reason", null)} />
                : <div className="run-done">
                    {(m.steps?.length ?? 0) > 0 && <Process steps={stepsOf(m.steps)} onOpen={() => openSide(m.id, "reason", null)} />}
                    <AnswerFooter runId={m.run_id} status={m.status} marked={m.marked_wrong} expired={m.expired}
                      onMarked={() => setMessages((ms) => ms.map((x) => (x.id === m.id ? { ...x, marked_wrong: true } : x)))} />
                  </div>}
            </div>,
            m !== live && m.status === "failed" && <Failed key={`${m.id}-f`} onAct={(a) => act(m, a)} failure={m.failure
              ?? { step: m.failed_step ?? "回答", source: "本系统", kind: "", actions: k === all.length - 1 ? ["rerun"] : [] }} />,
            m === live && net?.lost && <Notice key="lost">没有连上，回答仍在后台继续。<button type="button" onClick={net.now}>重新连接</button></Notice>,
            m !== live && m.id === compacted?.at && <Compacted key={compacted.id} conversation={cid!} id={compacted.id} count={compacted.count} />])}
        </div>
        <div className="ask-input">
          {notice && <Alert type="warning" showIcon message={notice} />}
          <Space wrap size={4}>
            <Typography.Text type="secondary">当前对象：</Typography.Text>
            {focus.length === 0 ? <Typography.Text type="secondary">无</Typography.Text> : focus.map((f) => (
              <Tag key={f.id} closable onClose={() => saveFocus(focus.filter((x) => x.id !== f.id))}><ObjectRef o={f} names={names} /></Tag>
            ))}
            {narrowed && <Tag closable onClose={() => setNarrowed(null)}>范围：{narrowed.name} · {narrowedText(named(narrowed))}</Tag>}
          </Space>
          <div className="ask-send">
            <Input.TextArea aria-label="问题" autoSize={{ minRows: 1, maxRows: 6 }} value={question}
              onChange={(e) => setQuestion(e.target.value)} placeholder="问规则，或说出学生、申请…"
              onKeyDown={(e) => { if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing || e.keyCode === 229) return; e.preventDefault(); submit(); }} />
            {generating && <Button danger onClick={stop}>停止</Button>}
            <Button type="primary" shape="circle" aria-label="发送" title="发送" disabled={!question.trim() || over > 0 || generating} onClick={submit}>↑</Button>
          </div>
          {over > -LONGEST / 10 && <div className={over > 0 ? "ask-count ask-over" : "ask-count"} role="status">
            {over > 0 ? `超出 ${over.toLocaleString()} 字，每一问最多 2 万字` : `${question.length.toLocaleString()} / ${LONGEST.toLocaleString()} 字`}</div>}
          {extra.meter && extra.meter.rounds > 0 && <MeterLine m={extra.meter} />}
          <Typography.Text type="secondary" className="ask-notice">对话会用于改进 AI。“AI 归纳”可能有错，以“系统判定”和依据为准。</Typography.Text>
        </div>
      </div>
      {side && sideMsg && (
        <aside className="ask-side" aria-label="推理侧栏">
          <Inspector key={sideMsg.id || side.key} parts={sideMsg.parts} steps={stepsOf(sideMsg.steps, sideMsg.thinking)} graph={sideMsg.graph ?? { nodes: [], edges: [] }}
            tab={side.tab} onTab={(t) => showSide({ ...side, tab: t })} focus={side.focus} onClose={closeSide} expired={sideMsg.expired}
            title={all.length > 1
              ? <Select variant="borderless" aria-label="看哪一问" value={side.key} onChange={(k) => openSide(k, side.tab, null)} popupMatchSelectWidth={false}
                  options={all.map((m, k) => ({ value: keyOf(m), label: `第 ${k + 1} 问 · ${m.question}` }))} />
              : <Typography.Text strong ellipsis>{sideMsg.question}</Typography.Text>} />
        </aside>
      )}
    </div>
  );
}

/** 改过的筛选换成业务名称。 */
const named = (n: Narrowed) => Object.fromEntries(Object.entries(n.values).map(([k, v]) => [COMPONENTS[n.component]?.filters?.[k] ?? k, v]));

/** 会话按最近更新分成今天、最近七天、更早；接口已按时间倒序。 */
function periods(convs: Conv[]): [string, Conv[]][] {
  const today = new Date().setHours(0, 0, 0, 0);
  const of = (c: Conv) => { const t = new Date(c.updated_at).getTime(); return t >= today ? "今天" : t >= today - 6 * 864e5 ? "最近七天" : "更早"; };
  return ["今天", "最近七天", "更早"].map((n): [string, Conv[]] => [n, convs.filter((c) => of(c) === n)]).filter(([, l]) => l.length);
}
