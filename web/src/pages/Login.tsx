import { useState } from "react";
import { Alert, Button, Card, Form, Input } from "antd";
import { api } from "../api";

export function Login({ onLoggedIn }: { onLoggedIn: () => void }) {
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState(false);
  const submit = async (v: { login: string; password: string }) => {
    setBusy(true);
    const { response } = await api.POST("/api/session", { body: v });
    setBusy(false);
    if (response.ok) onLoggedIn();
    else setError(true);
  };
  return (
    <div className="login-page">
      <Card title="登录" style={{ width: 360 }}>
        {error && <Alert type="error" message="登录失败" style={{ marginBottom: 16 }} />}
        <Form layout="vertical" onFinish={submit}>
          <Form.Item name="login" label="登录名" rules={[{ required: true }]}><Input autoFocus /></Form.Item>
          <Form.Item name="password" label="密码" rules={[{ required: true }]}><Input.Password /></Form.Item>
          <Button type="primary" htmlType="submit" loading={busy} block>登录</Button>
        </Form>
      </Card>
    </div>
  );
}
