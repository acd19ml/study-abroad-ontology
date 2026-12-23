-- 去掉“保留冲突，暂不裁决”：没有核实的冲突一直留在待处理，以前这样确认过的改回未确认（Q-281、Q-290）
UPDATE requirement_conflict SET human_confirmation = NULL WHERE human_confirmation = '保留冲突，暂不裁决';
