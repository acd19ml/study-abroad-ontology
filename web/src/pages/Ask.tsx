// 问 AI（PRD F8；模块设计 ask_ai.md；回答协议 ask-ai-answer.md）。三栏：会话列表、对话、推理侧栏（画板 8）。
// 从对象页面进入时带 ?focus=对象编号:实例ID&name=名称，新建以它为焦点的会话。重试就是再发一次。
import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Alert, Button, Card, Empty, Input, Popconfirm, Select, Space, Tag, Typography } from "antd";
import { get, post } from "../api";
import { refresh, useGet } from "../data";
import { Answer, ObjectRef, type Instance, type Part, type Step } from "../ask/Answer";
import { Inspector, stepsOf, type Focus, type GraphData, type SavedStep } from "../ask/Inspector";
import { readEvents } from "../ask/stream";
import { AnswerFooter } from "../ask/Feedback";
import { COMPONENTS } from "../components";

type Conv = { id: string; title: string | null; updated_at: string };
type Message = { id: string; question: string; status: string; parts: Part[]; focus: Instance[] | null; failed_step?: string | null;
  run_id?: string | null; marked_wrong?: boolean; expired?: boolean; steps?: (Step | SavedStep)[]; graph?: GraphData | null; progress?: { done: number; total: number } | null };
// 侧栏看哪一问：key 为消息 ID，生成中为 "live"；follow 表示跟随最新一问（手动切换后不再跳转，Q-134）
type Side = { key: string; tab: string; focus: Focus; follow: boolean };

const json = (method: string, path: string, body?: unknown) => fetch(new Request(new URL(path, window.location.origin), {
  method, headers: { "content-type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) }));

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
  const loadMessages = (id: string) => get<{ focus: Instance[] | null; messages: Message[] }>(`/api/conversations/${id}/messages`)
    .then((d) => { setMessages(d?.messages ?? []); setFocus(d?.focus ?? []); });

  useEffect(() => {
    const f = search.get("focus");
    if (!cid && f && !started.current) {
      started.current = true;
      const [type, id] = [f.slice(0, f.lastIndexOf(":")), f.slice(f.lastIndexOf(":") + 1)];
      const inst: Instance = { 类型: type, id, ...(search.get("name") ? { 名称: search.get("name")! } : {}) };
      post<{ id: string }>("/api/conversations", { focus: [inst] }).then(([ok, d]) => ok && nav(`/ask/${d.id}`, { replace: true }));
    }
  }, []);
  useEffect(() => { setLive(null); setNotice(null); showSide(null); if (cid) loadMessages(cid).then(() => setToEnd((n) => n + 1)); else { setMessages([]); setFocus([]); } }, [cid]);

  const saveFocus = async (f: Instance[]) => {
    setFocus(f);
    if (cid) await json("PUT", `/api/conversations/${cid}/focus`, { focus: f.length ? f : null });
  };

  const update = (fn: (m: Message) => Message) => {
    liveRef.current = fn(liveRef.current!);
    setLive(liveRef.current);
  };

  const onEvent = (kind: string, d: any) => {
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
    else if (kind === "progress") update((m) => ({ ...m, progress: d }));
    else if (kind === "table") update((m) => {
      const at = m.parts.findIndex((p) => p.type === "table" && p.table === d.table);
      if (at < 0) return { ...m, parts: [...m.parts, d] };
      const parts = [...m.parts];
      const old = parts[at] as Extract<Part, { type: "table" }>;
      parts[at] = { ...old, rows: [...old.rows, ...d.rows] };  // 之后的结果只追加新行
      return { ...m, parts };
    });
    else if (kind === "card" || kind === "component" || kind === "choices" || kind === "text") update((m) => ({ ...m, id: d.message, parts: [...m.parts, d] }));
    else if (kind === "end") update((m) => ({ ...m, status: d.status, failed_step: d.failed_step ?? null }));
  };

  const send = async (q: string) => {
    let id = cid;
    if (!id) {
      const [ok, d] = await post<{ id: string }>("/api/conversations", { focus: focus.length ? focus : null });
      if (!ok) return;
      id = d.id;
    }
    setNotice(null);
    liveRef.current = { id: "", question: q, status: "generating", parts: [], focus, steps: [] };
    setLive(liveRef.current);
    setToEnd((n) => n + 1);
    setQuestion("");
    const r = await json("POST", `/api/conversations/${id}/messages`,
      { question: q, focus: focus.length ? focus : null, idempotency_key: crypto.randomUUID() });
    if (!r.ok) {
      const d = await r.json().catch(() => ({}));
      setLive(null);
      setQuestion(q);
      return setNotice(r.status === 503 ? "问 AI 还没配置大模型" : r.status === 409 ? "上一问还在生成，先停止再发问" : d.detail ?? "发问失败");
    }
    await readEvents(r, onEvent);
    await loadMessages(id);
    const liveId = liveRef.current?.id;
    if (sideRef.current?.key === "live" && liveId) showSide({ ...sideRef.current, key: liveId });
    setLive(null);
    void refresh();
    if (id !== cid) nav(`/ask/${id}`);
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
  const generating = live?.status === "generating";

  const title = convs.find((c) => c.id === cid)?.title ?? (cid ? "未提问的会话" : "新会话");
  const all = [...messages, ...(live ? [live] : [])];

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
            </div>,
            <div key={`${m.id || k}-a`} className="ask-answer">
              <Answer components={COMPONENTS} parts={m.parts} steps={stepsOf(m.steps)} nodes={m.graph?.nodes} progress={m.progress} status={m.status} failed={m.failed_step}
                names={names} chosen={focus.map((f) => f.id)}
                onChoose={(i) => { saveFocus([i]); setQuestion((q) => q || m.question); }}
                onReason={() => openSide(keyOf(m), "reason", null)}
                onCite={(para, n) => openSide(keyOf(m), "basis", { para, n })} />
              {m !== live && <AnswerFooter runId={m.run_id} status={m.status} marked={m.marked_wrong} expired={m.expired}
                onMarked={() => setMessages((ms) => ms.map((x) => (x.id === m.id ? { ...x, marked_wrong: true } : x)))} />}
            </div>])}
        </div>
        <div className="ask-input">
          {notice && <Alert type="warning" showIcon message={notice} />}
          <Space wrap size={4}>
            <Typography.Text type="secondary">当前对象：</Typography.Text>
            {focus.length === 0 ? <Typography.Text type="secondary">无</Typography.Text> : focus.map((f) => (
              <Tag key={f.id} closable onClose={() => saveFocus(focus.filter((x) => x.id !== f.id))}><ObjectRef o={f} names={names} /></Tag>
            ))}
          </Space>
          <div className="ask-send">
            <Input.TextArea aria-label="问题" autoSize={{ minRows: 1, maxRows: 6 }} value={question}
              onChange={(e) => setQuestion(e.target.value)} placeholder="问规则，或说出学生、申请…" />
            {generating && <Button danger onClick={stop}>停止</Button>}
            <Button type="primary" shape="circle" aria-label="发送" title="发送" disabled={!question.trim() || generating} onClick={() => send(question.trim())}>↑</Button>
          </div>
          <Typography.Text type="secondary" className="ask-notice">对话会用于改进 AI。“AI 归纳”可能有错，以“系统判定”和依据为准。</Typography.Text>
        </div>
      </div>
      {side && sideMsg && (
        <aside className="ask-side" aria-label="推理侧栏">
          <Inspector key={sideMsg.id || side.key} parts={sideMsg.parts} steps={stepsOf(sideMsg.steps)} graph={sideMsg.graph ?? { nodes: [], edges: [] }}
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

/** 会话按最近更新分成今天、最近七天、更早；接口已按时间倒序。 */
function periods(convs: Conv[]): [string, Conv[]][] {
  const today = new Date().setHours(0, 0, 0, 0);
  const of = (c: Conv) => { const t = new Date(c.updated_at).getTime(); return t >= today ? "今天" : t >= today - 6 * 864e5 ? "最近七天" : "更早"; };
  return ["今天", "最近七天", "更早"].map((n): [string, Conv[]] => [n, convs.filter((c) => of(c) === n)]).filter(([, l]) => l.length);
}
