// 读 SSE（回答协议第 4 节）：fetch 返回的事件流按 “id: / event: / data:” 解析，逐个交给 onEvent；id 用于断线后接着接收。
export async function readEvents(resp: Response, onEvent: (kind: string, data: any, id: number) => void): Promise<void> {
  const reader = resp.body!.getReader();
  const dec = new TextDecoder();
  let buf = "", ended = false;
  const flush = (block: string) => {
    let kind = "message", id = 0;
    const data: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) kind = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).trim());
      else if (line.startsWith("id:")) id = Number(line.slice(3));
    }
    if (!data.length) return;
    ended = kind === "end";
    onEvent(kind, JSON.parse(data.join("\n")), id);
  };
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      flush(buf.slice(0, i));
      buf = buf.slice(i + 2);
    }
  }
  if (buf.trim()) flush(buf);
  if (!ended) throw new Error("连接在回答结束前断开");
}
