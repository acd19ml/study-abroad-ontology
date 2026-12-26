// 问 AI 回答底部（US-1901-AC5）：提问本人标“答错了”（可附一句说明）。
import { useState } from "react";
import { Link } from "react-router-dom";
import { Button, Input, Modal, Space, Tag } from "antd";
import { post } from "../api";

export function AnswerFooter({ runId, status, marked, expired, onMarked }: {
  runId?: string | null; status: string; marked?: boolean; expired?: boolean; onMarked: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  if (!runId || !["completed", "stopped"].includes(status)) return null;
  const submit = async () => {
    setBusy(true);
    const [ok] = await post(`/api/runs/${runId}/feedback`, { note: note.trim() || null });
    setBusy(false);
    if (ok) { setOpen(false); onMarked(); }
  };
  return (
    <Space size="small" className="ask-footer">
      {marked ? <Link to="/feedback" title="看后来怎样了"><Tag>已反馈</Tag></Link> : expired ? null : <Button size="small" type="text" onClick={() => setOpen(true)}>答错了</Button>}
      <Modal title="这个回答答错了" open={open} okText="提交" cancelText="取消" confirmLoading={busy} onOk={submit}
        onCancel={() => setOpen(false)}>
        <Input.TextArea aria-label="说明（可不填）" value={note} onChange={(e) => setNote(e.target.value)} rows={3}
          placeholder="哪里不对，一句话即可；由模型负责人查原因并改正，在“我的反馈”中看结果" />
      </Modal>
    </Space>
  );
}
