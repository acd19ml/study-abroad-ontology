-- 问 AI 的步骤、发送的内容和恢复（ask-ai-run.md 第 5 节）
CREATE TABLE llm_prompt (
  id text PRIMARY KEY,
  system text NOT NULL,
  tools jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE run_step (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id uuid NOT NULL REFERENCES run(id),
  seq integer NOT NULL,
  kind text NOT NULL CHECK (kind IN ('model', 'tool')),
  actor text NOT NULL,
  name text NOT NULL,
  input jsonb,
  output jsonb,
  status text NOT NULL CHECK (status IN ('running', 'done', 'failed', 'interrupted')),
  elements text[] NOT NULL DEFAULT '{}',
  started_at timestamptz NOT NULL DEFAULT now(),
  duration_ms integer,
  UNIQUE (run_id, seq)
);
CREATE INDEX llm_call_step ON llm_call (step_id);

ALTER TABLE run ALTER COLUMN outcome DROP NOT NULL,  -- 问 AI 在开始时写入，结束前没有结果
  ADD COLUMN message_id uuid REFERENCES conversation_message(id),
  ADD COLUMN prompt_id text REFERENCES llm_prompt(id),
  ADD COLUMN llm text,
  ADD COLUMN resumable boolean NOT NULL DEFAULT false,
  ADD COLUMN app_version text;
CREATE INDEX run_message ON run (message_id);
ALTER TABLE conversation_message
  ADD COLUMN sent_question text,
  ADD COLUMN sent_answer text,
  ADD COLUMN failure jsonb,
  ADD COLUMN action_key text;

UPDATE run r SET message_id = m.id FROM conversation_message m WHERE m.run_id = r.id AND r.kind = 'ask';
-- 以前的步骤和返回在 run.detail 中，转存过来；它们不能用来继续
INSERT INTO run_step (run_id, seq, kind, actor, name, input, output, status, elements, started_at, duration_ms)
SELECT r.id, s.n, CASE WHEN s.v->>'tool' IS NULL THEN 'model' ELSE 'tool' END, coalesce(s.v->>'actor', '读取'), coalesce(s.v->>'tool', s.v->>'label', ''),
       jsonb_strip_nulls(jsonb_build_object('args', s.v->'args')),
       jsonb_strip_nulls(jsonb_build_object('tid', s.v->'ret', 'usage', s.v->'tokens', 'status', coalesce(r.detail->'returns'->(s.v->>'ret')->'状态', s.v->'status'),
                                            'return', r.detail->'returns'->(s.v->>'ret'))),
       'done', ARRAY(SELECT jsonb_array_elements_text(coalesce(nullif(s.v->'elements', 'null'), '[]'))), r.started_at, (s.v->>'ms')::integer
FROM run r, jsonb_array_elements(CASE jsonb_typeof(r.detail->'steps') WHEN 'array' THEN r.detail->'steps' ELSE '[]' END) WITH ORDINALITY AS s(v, n)
WHERE r.kind = 'ask';
UPDATE run SET detail = detail - 'steps' - 'returns' - 'history' WHERE kind = 'ask';
