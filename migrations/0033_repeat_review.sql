-- 前后两问相似的，运营查看后的处理（Q-343）：gap 是缺什么，正常追问的为空。判为答错的记在 run_evaluation，不在这里重复。
CREATE TABLE repeat_review (
    run_id      uuid PRIMARY KEY REFERENCES run(id),
    gap         text CHECK (gap IN ('没有数据', '功能未上线')),
    reviewed_by uuid NOT NULL REFERENCES app_user(id),
    reviewed_at timestamptz NOT NULL DEFAULT now()
);
