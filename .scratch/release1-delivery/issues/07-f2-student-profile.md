# 07 F2 学生与背景事实

Status: ready-for-agent
Type: task
Blocked by: 06
出处：Q-230。记录：2026-12-20。

`student_profile`、`files`、`llm`：文件转文字兜底链（文字层 → OCR → 大模型读图 → 顾问粘贴）、成绩单模板（`ext.apply.transcript_template`）、AI 提取背景事实（执行前确认，逐条确认）、`llm` 出口（去标识、重试、费用记录）。

## 完成条件
- 门禁通过；大模型调用用评测样例测，测试中不调用真实接口。
- 浏览器走查：建学生 → 上传材料 → 确认背景事实 → 上传成绩单。
