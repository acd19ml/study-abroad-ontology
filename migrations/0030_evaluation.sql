-- 评价、归因与考题（observe.md 第 3 节；Q-310、Q-324、Q-327）。
-- 评价：程序检查、提问人、抽查、大模型评估存在一处。取代 run_feedback。
CREATE TABLE run_evaluation (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id uuid NOT NULL REFERENCES run(id),
  source text NOT NULL CHECK (source IN ('program', 'asker', 'spot', 'llm')),
  criterion text NOT NULL,
  version int NOT NULL DEFAULT 1,
  passed boolean NOT NULL,
  note text,
  user_id uuid REFERENCES app_user(id),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK ((user_id IS NULL) = (source IN ('program', 'llm'))),
  UNIQUE NULLS NOT DISTINCT (run_id, source, criterion, version, user_id)
);

-- 已有的反馈转入；同一人对同一回答标过几次的，取最近一次写了说明的
INSERT INTO run_evaluation (id, run_id, source, criterion, passed, note, user_id, created_at, updated_at)
SELECT DISTINCT ON (run_id, user_id) id, run_id, 'asker', '结论正确', false, note, user_id, created_at, created_at
FROM run_feedback ORDER BY run_id, user_id, (note IS NULL), created_at DESC;
DROP TABLE run_feedback;

-- 归因：每个答错的运行一行。draft 是大模型的起草，不覆盖人填写的内容。
CREATE TABLE run_attribution (
  run_id uuid PRIMARY KEY REFERENCES run(id),
  created_at timestamptz NOT NULL DEFAULT now(),
  draft jsonb,
  layer text CHECK (layer IN ('invalid', 'data', 'model', 'meta', 'service', 'retrieval', 'writing', 'other')),
  topic text,
  impact text CHECK (impact IN ('high', 'medium', 'low')),
  note text,
  same_as uuid REFERENCES run_attribution(run_id),
  confirmed_by uuid REFERENCES app_user(id),
  confirmed_at timestamptz,
  change text,
  fixed_model text,
  fixed_app text,
  fixed_at timestamptz,
  CHECK (same_as <> run_id),
  CHECK ((confirmed_at IS NULL) = (layer IS NULL AND same_as IS NULL)),
  CHECK (fixed_at IS NULL OR confirmed_at IS NOT NULL)
);
INSERT INTO run_attribution (run_id, created_at) SELECT run_id, min(created_at) FROM run_evaluation WHERE source = 'asker' GROUP BY run_id;

-- 再问一次：新的运行记着它核对的是哪一次。
ALTER TABLE run ADD COLUMN recheck_of uuid REFERENCES run(id);
CREATE INDEX run_recheck ON run (recheck_of) WHERE recheck_of IS NOT NULL;

-- 考题：由人确认的标准答案，内容为虚构资料，长期保留。
CREATE TABLE exam_case (
  run_id uuid PRIMARY KEY REFERENCES run_attribution(run_id),
  question text NOT NULL,
  behavior text NOT NULL CHECK (behavior IN ('answer', 'decline', 'choose')),
  conclusion text NOT NULL,
  must text[] NOT NULL DEFAULT '{}',
  must_not text[] NOT NULL DEFAULT '{}',
  variants text[] NOT NULL DEFAULT '{}',
  basis text[] NOT NULL DEFAULT '{}',
  settled boolean NOT NULL DEFAULT false,
  confirmed_by uuid NOT NULL REFERENCES app_user(id),
  confirmed_at timestamptz NOT NULL,
  exported_at timestamptz
);

-- 起草归因请求大模型，费用记在它自己的运行上。
ALTER TABLE run DROP CONSTRAINT run_kind_check;
ALTER TABLE run ADD CONSTRAINT run_kind_check CHECK (kind IN ('ask', 'ai_activity', 'file_parse', 'activity', 'compaction', 'attribution'));
