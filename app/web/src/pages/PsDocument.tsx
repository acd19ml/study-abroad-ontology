// PS 稿件页（A 类：按模型和设计稿 1797316337-442b 画板 3a 写，Q-147）。
// 左：版本时间线；中：正文与计数；右：检查单、交付说明、修改意见。没有编辑正文的入口：修改只来自 AI 依据反馈修改，或上传学生自改稿。
// 下一步只是建议，不拦操作；前置条件不满足时按钮不可用并说明原因（Q-138）。
import { useEffect, useMemo, useState } from "react";
import {
  Alert, Button, Card, Col, DatePicker, Dropdown, Input, InputNumber, Modal, Radio, Row, Select, Space, Tag, Timeline, Tooltip,
  Typography, message,
} from "antd";
import { AskAbout, client, Label, Val, Violation, useLabel, type ViolationT } from "../components/model";
import type { components } from "../gen/api";
import { limits } from "./Application";

// 检查单按意见类别分组（Q-154、Q-158）；类别取值编号来自模型 obj.apply.check_comment/category
const categories = ["bottom_line", "to_confirm", "quality", ""] as const;

type Doc = components["schemas"]["PsDocument"];
type Version = components["schemas"]["PsVersion"];
type App = components["schemas"]["Application"];
type Draft = { handling?: "agreed" | "rejected"; reject_reason?: string; wording?: string };

const idem = () => ({ header: { "Idempotency-Key": crypto.randomUUID() } });
const statusColor: Record<string, string> = { pending_check: "default", check_passed: "green", check_failed: "red", student_final_confirmed: "blue" };

function nextStep(v: Version, mode?: string | null): string {
  const pending = v.check_comments.filter((c) => !c.handling).length;
  const countsMissing = mode === "per_point" ? v.answers.some((a) => a.word_count == null) || v.answers.length === 0 : v.word_count == null;
  if (v.status === "student_final_confirmed") return "已定稿";
  if (countsMissing) return "录入词数和字符数（录入即检查长度）";
  if (pending > 0) return `处理检查意见 · ${pending} 条待处理`;
  if (v.status === "check_passed") return "学生说定稿时：录入学生最终确认";
  return "等学生回复：让 AI 修改 / 上传自改稿 / 录入核对确认";
}

export function PsDocumentPage({ id }: { id: string }) {
  const name = useLabel();
  const [doc, setDoc] = useState<Doc>();
  const [app, setApp] = useState<App>();
  const [sel, setSel] = useState<string>();
  const [viol, setViol] = useState<ViolationT>();
  const [drafts, setDrafts] = useState<Record<number, Draft>>({});
  const [added, setAdded] = useState<{ text: string; category: "bottom_line" | "to_confirm" | "quality"; wording?: string }[]>([]);
  const [revisionMsg, setRevisionMsg] = useState<string>();
  const [modal, setModal] = useState<"counts" | "upload" | "review" | null>(null);

  const load = async (selectLatest = false) => {
    const { data } = await client.GET("/ps_documents/{id}", { params: { path: { id } } });
    if (!data) return;
    setDoc(data);
    if (!app || app.id !== data.application_id) {
      const a = await client.GET("/applications/{id}", { params: { path: { id: data.application_id } } });
      setApp(a.data);
    }
    if (selectLatest || !sel) setSel(data.versions[data.versions.length - 1]?.id);
  };
  useEffect(() => { load(true); }, [id]);

  const v = useMemo(() => doc?.versions.find((x) => x.id === sel), [doc, sel]);
  if (!doc || !app || !v) return null;
  const req = app.program_requirement;
  const isCurrent = v.facts.is_current_version === "是";

  // 每个命令返回回执或违反的规则；成功后重新读取
  const act = async (p: Promise<{ data?: components["schemas"]["Receipt"]; error?: unknown }>, ok: string, latest = false) => {
    const { data, error } = await p;
    if (error) { setViol(error as ViolationT); return undefined; }
    setViol(undefined);
    const followed = (data?.followed ?? []).map((f) => name(f.activity)).join("、");
    message.success(followed ? `${ok}；随后自动：${followed}` : ok);
    await load(latest);
    return data;
  };

  const confirmComments = async () => {
    const handled = Object.entries(drafts).filter(([, d]) => d.handling).map(([seq, d]) => ({
      seq: Number(seq), handling: d.handling!, reject_reason: d.handling === "rejected" ? (d.reject_reason as never) ?? "other" : null,
      wording: d.wording ?? null,
    }));
    const r = await act(client.POST("/activities/handle_check_comments", { params: idem(), body: { ps_version_id: v.id, handled, added } }), "检查意见已处理");
    if (r) { setDrafts({}); setAdded([]); setRevisionMsg(r.outputs ? Object.values(r.outputs)[0] : undefined); }
  };

  const finalDisabled = v.status !== "check_passed" ? `需要${name("ps_version.status.check_passed")}` : !isCurrent ? "不是当前版本" : "";
  const moreItems = [
    { key: "counts", label: "录入或改正计数", disabled: v.status === "student_final_confirmed" },
    { key: "revise", label: "✦ 让 AI 修改" },
    { key: "upload", label: "上传学生自改稿" },
    { key: "review", label: name("record_student_review") },
    { key: "final", label: <Tooltip title={finalDisabled}>{name("record_final_confirmation")}</Tooltip>, disabled: !!finalDisabled },
  ];
  const onMore = async ({ key }: { key: string }) => {
    if (key === "revise") await act(client.POST("/activities/revise_ps", { params: idem(), body: { ps_document_id: doc.id } }), "已形成新版本", true);
    else if (key === "final") await act(client.POST("/activities/record_final_confirmation", { params: idem(), body: { ps_version_id: v.id } }), "已录入学生最终确认");
    else setModal(key as "counts" | "upload" | "review");
  };

  const pending = v.check_comments.filter((c) => !c.handling).length;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 12 }}>
        <div>
          <Typography.Title level={4} style={{ margin: 0 }}><Label k="obj.apply.ps_document" /> · {app.school} {app.program_name}<AskAbout object="obj.apply.ps_document" id={id} /></Typography.Title>
          <Typography.Text type="secondary"><a href={`#/students/${app.student_id}`}>{app.student_name}</a> · {app.season} · 上限 {limits(req)}（<a href={`#/applications/${app.id}`}>项目要求</a>）</Typography.Text>
        </div>
        <Space>
          <span>下一步：<b>{nextStep(v, req.ps_answer_mode)}</b></span>
          <Dropdown menu={{ items: moreItems, onClick: onMore }}><Button>更多 ▾</Button></Dropdown>
        </Space>
      </div>
      {viol && <Violation v={viol} onClose={() => setViol(undefined)} />}
      {!isCurrent && <Alert type="info" showIcon message="这是旧版本，只供对照；操作针对当前版本" />}

      <Row gutter={16}>
        <Col xs={24} md={5}>
          <Card size="small" title="版本">
            <Timeline items={[...doc.versions].reverse().map((x) => ({
              color: x.id === sel ? "blue" : "gray",
              children: (
                <a onClick={() => setSel(x.id)} style={{ color: "inherit", fontWeight: x.id === sel ? 600 : 400 }}>
                  第 {x.version_no} 稿{x.facts.is_current_version === "是" ? " · 当前" : ""}<br />
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}><Val k="ps_version.origin" v={x.origin} /> · <Val k="ps_version.status" v={x.status} /></Typography.Text>
                </a>
              ),
            }))} />
          </Card>
        </Col>

        <Col xs={24} md={11}>
          <Card size="small" title={<Space>第 {v.version_no} 稿 <Val k="ps_version.language" v={v.language} /></Space>}
            extra={<Typography.Text type="secondary">
              {req.ps_answer_mode === "per_point"
                ? v.answers.map((a) => `回答 ${a.seq}：${a.word_count ?? "?"} 词`).join(" · ") || "回答计数未录"
                : `${v.word_count ?? "?"} 词 / ${v.char_count ?? "?"} 字符`} · 从网申系统读出</Typography.Text>}>
            <Typography.Paragraph style={{ whiteSpace: "pre-wrap" }}>{v.body}</Typography.Paragraph>
            {v.student_reviewed_on && <Tag><Label k="ps_version.student_reviewed_on" />：{v.student_reviewed_on}</Tag>}
          </Card>
        </Col>

        <Col xs={24} md={8} style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <Card size="small" title={`第 ${v.version_no} 稿 · 检查单`} extra={<Typography.Text type="secondary">内容检查完成后自动交你</Typography.Text>}>
            <div style={{ marginBottom: 12 }}>
              <b>长度检查</b>（系统）：<Val k="ps_version.status" v={v.status} tag color={statusColor[v.status]} />
              <Label k="ps_over_limit" />：<Val k="ps_over_limit" v={v.facts.ps_over_limit} />
              <div style={{ fontSize: 12, color: "#888" }}>不能驳回；认为不对时改正计数</div>
            </div>
            <b>内容检查</b>（<Label k="comments_handling" />：{v.facts.comments_handling}）
            {categories.map((cat) => {
              const group = v.check_comments.filter((c) => (c.category ?? "") === cat);
              if (group.length === 0) return null;
              return (
                <div key={cat || "none"} style={{ marginTop: 8 }}>
                  <div style={{ fontSize: 12, fontWeight: 600 }}>{cat ? <Val k="check_comment.category" v={cat} /> : "未分类"}（{group.length}）</div>
            {group.map((c) => {
              const d = drafts[c.seq] ?? {};
              return (
                <div key={c.seq} style={{ borderTop: "1px solid #eee", padding: "8px 0" }}>
                  <div><Tag color={c.origin === "ai" ? "purple" : "default"}><Val k="check_comment.origin" v={c.origin} /></Tag>{c.text}</div>
                  {c.quote && <div style={{ fontSize: 12, color: "#666" }}><Label k="check_comment.quote" />：“{c.quote}”</div>}
                  {c.basis && <div style={{ fontSize: 12, color: "#666" }}><Label k="check_comment.basis" />：{c.basis}</div>}
                  {c.handling ? (
                    <div style={{ fontSize: 12 }}>已<Val k="check_comment.handling" v={c.handling} />{c.reject_reason && <> · <Val k="check_comment.reject_reason" v={c.reject_reason} /></>}</div>
                  ) : isCurrent && (
                    <Space direction="vertical" style={{ width: "100%", marginTop: 4 }}>
                      <Radio.Group size="small" value={d.handling} onChange={(e) => setDrafts({ ...drafts, [c.seq]: { ...d, handling: e.target.value } })}
                        options={[{ value: "agreed", label: name("check_comment.handling.agreed") }, { value: "rejected", label: name("check_comment.handling.rejected") }]} optionType="button" />
                      {d.handling === "rejected" && (
                        <Select size="small" placeholder={name("check_comment.reject_reason")} value={d.reject_reason} style={{ width: "100%" }}
                          onChange={(r) => setDrafts({ ...drafts, [c.seq]: { ...d, reject_reason: r } })}
                          options={["fact_unrecorded", "wrong_judgment", "student_insists", "other"].map((k) => ({ value: k, label: name(`check_comment.reject_reason.${k}`) }))} />
                      )}
                      {d.handling === "agreed" && (
                        <Input size="small" placeholder={`${name("check_comment.wording")}（可不改）`} value={d.wording}
                          onChange={(e) => setDrafts({ ...drafts, [c.seq]: { ...d, wording: e.target.value } })} />
                      )}
                    </Space>
                  )}
                </div>
              );
            })}
                </div>
              );
            })}
            {isCurrent && (
              <>
                {added.map((a, i) => (
                  <Space.Compact key={i} style={{ width: "100%", marginTop: 8 }}>
                    <Select size="small" value={a.category} style={{ width: 96 }}
                      onChange={(k) => setAdded(added.map((x, j) => (j === i ? { ...x, category: k } : x)))}
                      options={categories.filter(Boolean).map((k) => ({ value: k, label: name(`check_comment.category.${k}`) }))} />
                    <Input.TextArea autoSize placeholder="补一条（AI 漏了的）" value={a.text}
                      onChange={(e) => setAdded(added.map((x, j) => (j === i ? { ...x, text: e.target.value } : x)))} />
                  </Space.Compact>
                ))}
                <Space style={{ marginTop: 12 }} wrap>
                  <Button size="small" onClick={() => setAdded([...added, { text: "", category: "quality" }])}>＋ 补一条</Button>
                  <Button type="primary" size="small" onClick={confirmComments}
                    disabled={pending > 0 && Object.values(drafts).filter((d) => d.handling).length < pending}>确认，生成修改意见</Button>
                </Space>
                {pending > 0 && <div style={{ fontSize: 12, color: "#888", marginTop: 4 }}>还有 {pending} 条待处理</div>}
              </>
            )}
          </Card>

          {revisionMsg !== undefined && (
            <Card size="small" title="修改意见" extra={<Button size="small" onClick={() => { navigator.clipboard.writeText(revisionMsg); message.success("已复制"); }}>复制</Button>}>
              <Typography.Paragraph style={{ whiteSpace: "pre-wrap", marginBottom: 4 }}>{revisionMsg || "（没有认同的意见）"}</Typography.Paragraph>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>由你复制到微信；系统不对外发送</Typography.Text>
            </Card>
          )}

          <Card size="small" title={<Label k="ps_version.delivery_notes" />}>
            <Typography.Paragraph style={{ whiteSpace: "pre-wrap", fontSize: 13 }}>{v.delivery_notes ?? "—"}</Typography.Paragraph>
          </Card>
        </Col>
      </Row>

      <CountsModal open={modal === "counts"} v={v} perPoint={req.ps_answer_mode === "per_point"} points={req.ps_points?.length ?? 0}
        onClose={() => setModal(null)}
        onOk={(b) => act(client.POST("/activities/record_ps_counts", { params: idem(), body: { ps_version_id: v.id, ...b } }), "计数已录入").then(() => setModal(null))} />
      <UploadModal open={modal === "upload"} perPoint={req.ps_answer_mode === "per_point"} points={req.ps_points?.length ?? 0}
        onClose={() => setModal(null)}
        onOk={(b) => act(client.POST("/activities/upload_student_edit", { params: idem(), body: { ps_document_id: doc.id, ...b } }), "已上传，形成新版本", true).then(() => setModal(null))} />
      <ReviewModal open={modal === "review"} onClose={() => setModal(null)}
        onOk={(date) => act(client.POST("/activities/record_student_review", { params: idem(), body: { ps_version_id: v.id, student_reviewed_on: date } }), "已录入学生核对确认").then(() => setModal(null))} />
    </div>
  );
}

type Counts = { word_count: number | null; char_count: number | null; answers: { seq: number; word_count: number | null }[] };

function CountFields({ perPoint, points, value, onChange }: { perPoint: boolean; points: number; value: Counts; onChange: (c: Counts) => void }) {
  return perPoint ? (
    <Space direction="vertical">
      {Array.from({ length: points }, (_, i) => i + 1).map((seq) => (
        <Space key={seq}>回答 {seq} <Label k="ps_answer.word_count" />
          <InputNumber min={0} value={value.answers.find((a) => a.seq === seq)?.word_count ?? null}
            onChange={(n) => onChange({ ...value, answers: [...value.answers.filter((a) => a.seq !== seq), { seq, word_count: n }] })} />
        </Space>
      ))}
    </Space>
  ) : (
    <Space>
      <Label k="ps_version.word_count" /><InputNumber min={0} value={value.word_count} onChange={(n) => onChange({ ...value, word_count: n })} />
      <Label k="ps_version.char_count" /><InputNumber min={0} value={value.char_count} onChange={(n) => onChange({ ...value, char_count: n })} />
    </Space>
  );
}

function CountsModal({ open, v, perPoint, points, onClose, onOk }: {
  open: boolean; v: Version; perPoint: boolean; points: number; onClose: () => void; onOk: (c: Counts) => void;
}) {
  const [c, setC] = useState<Counts>({ word_count: null, char_count: null, answers: [] });
  useEffect(() => {
    if (open) setC({ word_count: v.word_count ?? null, char_count: v.char_count ?? null, answers: v.answers.map((a) => ({ seq: a.seq, word_count: a.word_count ?? null })) });
  }, [open, v]);
  return (
    <Modal open={open} title="录入或改正计数" onCancel={onClose} onOk={() => onOk(c)} okText="录入并检查">
      <p style={{ color: "#888" }}>以网申系统读出的为准，系统只做比较。</p>
      <CountFields perPoint={perPoint} points={points} value={c} onChange={setC} />
    </Modal>
  );
}

function UploadModal({ open, perPoint, points, onClose, onOk }: {
  open: boolean; perPoint: boolean; points: number; onClose: () => void; onOk: (b: Counts & { body: string }) => void;
}) {
  const [body, setBody] = useState("");
  const [c, setC] = useState<Counts>({ word_count: null, char_count: null, answers: [] });
  return (
    <Modal open={open} title="上传学生自改稿" onCancel={onClose} okText="上传并检查" width={640}
      onOk={() => onOk({ body, ...c })} okButtonProps={{ disabled: !body.trim() }}>
      <p style={{ color: "#888" }}>第一步先粘贴文本；上传文件并解析随文件解析探针（Q-147）。<Label k="ps_version.origin" />固定为“<Val k="ps_version.origin" v="student_edit" />”。</p>
      <Input.TextArea rows={10} value={body} onChange={(e) => setBody(e.target.value)} placeholder="粘贴学生发回的正文" />
      <div style={{ marginTop: 12 }}><CountFields perPoint={perPoint} points={points} value={c} onChange={setC} /></div>
    </Modal>
  );
}

function ReviewModal({ open, onClose, onOk }: { open: boolean; onClose: () => void; onOk: (date: string) => void }) {
  const [d, setD] = useState<string>();
  return (
    <Modal open={open} title={<Label k="record_student_review" />} onCancel={onClose} onOk={() => d && onOk(d)} okButtonProps={{ disabled: !d }}>
      <Space><Label k="ps_version.student_reviewed_on" /><DatePicker onChange={(x) => setD(x?.format("YYYY-MM-DD"))} /></Space>
    </Modal>
  );
}
