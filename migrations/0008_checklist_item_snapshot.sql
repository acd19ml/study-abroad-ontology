-- 申请材料清单的清单项（Q-241）：材料改为发出清单时照录的文字（快照），不再引用材料要求；加类型；
-- 最终版本只有 PS 一项必须有。材料要求加类别（PS、其他），由该校解析规则标出，已有的行先记“其他”，下次同步改正。
ALTER TABLE checklist_item DROP CONSTRAINT IF EXISTS checklist_item_material_checklist_id_requirement_material_id_key;
DROP INDEX IF EXISTS checklist_item_requirement_material_id_idx;
ALTER TABLE checklist_item DROP COLUMN requirement_material_id;
ALTER TABLE checklist_item ADD COLUMN material text NOT NULL;
ALTER TABLE checklist_item ADD COLUMN kind text NOT NULL CHECK (kind IN ('ps', 'branch', 'other'));
ALTER TABLE checklist_item ALTER COLUMN final_version_id DROP NOT NULL;
ALTER TABLE checklist_item ADD CONSTRAINT checklist_item_material_checklist_id_material_key UNIQUE (material_checklist_id, material);

ALTER TABLE requirement_material ADD COLUMN category text NOT NULL DEFAULT 'other' CHECK (category IN ('ps', 'other'));
ALTER TABLE requirement_material ALTER COLUMN category DROP DEFAULT;
