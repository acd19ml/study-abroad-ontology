// 问 AI 回答底部（US-1901-AC5）：提问本人标“答错了”（可附一句说明）。
import { useState } from "react";
import { Button, Input, Modal, Space, Tag } from "antd";

const key = () => (globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random()}`);

export function AnswerFooter({ runId, status, marked, expired, onMarked }: {
  runId?: string | null; status: string; marked?: boolean; expired?: boolean; onMarked: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [idem] = useState(key);  // 同一次标记重试用同一个幂等键
  const [busy, setBusy] = useState(false);
  if (!runId || !["completed", "stopped"].includes(status)) return null;
  const submit = async () => {
    setBusy(true);
    const r = await fetch(new Request(new URL(`/api/runs/${runId}/feedback`, window.location.origin), {
      method: "POST", headers: { "content-type": "application/json", "idempotency-key": idem },
      body: JSON.stringify({ note: note.trim() || null }) }));
    setBusy(false);
    if (r.ok) { setOpen(false); onMarked(); }
  };
  return (
    <Space size="small" className="ask-footer">
      {marked ? <Tag>已反馈</Tag> : expired ? null : <Button size="small" type="text" onClick={() => setOpen(true)}>答错了</Button>}
      <Modal title="这个回答答错了" open={open} okText="提交" cancelText="取消" confirmLoading={busy} onOk={submit}
        onCancel={() => setOpen(false)}>
        <Input.TextArea aria-label="说明（可不填）" value={note} onChange={(e) => setNote(e.target.value)} rows={3}
          placeholder="哪里不对，一句话即可；只记录，由模型负责人归因后处理" />
      </Modal>
    </Space>
  );
}
