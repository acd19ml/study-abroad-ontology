# 各模块的清单

由 `scripts/inventory.py` 从代码生成，不手改；提交检查核对它与代码一致。类别和核对方法见[语义挖掘标准](../../../standards/semantic-mining.md)第 3、4 节。

- 位置写到函数，版本即本文件所在的提交。只列已上线的。
- 业务活动写的表由业务语义模型的后置结果得出；读的表是函数自己的 SQL 读到的，由规则模块按模型读取的不在内。
- 数据中实际出现的取值没有核对：需要读取生产数据。

| 模块 | 入口 | 处理 | 数据 | 出口 | 配置 |
|---|---|---|---|---|---|
| [activity](#activity) | 0 | 0 | 1 | 0 | 0 |
| [application](#application) | 16 | 21 | 4 | 0 | 0 |
| [ask_ai](#ask_ai) | 13 | 3 | 4 | 0 | 0 |
| [auth](#auth) | 0 | 0 | 4 | 0 | 1 |
| [calendar_day](#calendar_day) | 0 | 0 | 0 | 0 | 1 |
| [control](#control) | 1 | 1 | 1 | 0 | 0 |
| [db](#db) | 2 | 0 | 0 | 0 | 5 |
| [files](#files) | 6 | 5 | 2 | 0 | 9 |
| [gate](#gate) | 0 | 0 | 0 | 0 | 1 |
| [keep](#keep) | 0 | 0 | 0 | 0 | 1 |
| [llm](#llm) | 0 | 0 | 1 | 1 | 12 |
| [main](#main) | 0 | 0 | 0 | 0 | 2 |
| [notify](#notify) | 1 | 0 | 1 | 0 | 0 |
| [observe](#observe) | 17 | 9 | 8 | 0 | 1 |
| [page_store](#page_store) | 0 | 0 | 2 | 0 | 0 |
| [program_knowledge](#program_knowledge) | 11 | 17 | 16 | 1 | 4 |
| [ps](#ps) | 10 | 13 | 4 | 0 | 0 |
| [redis](#redis) | 0 | 0 | 1 | 0 | 1 |
| [scripts](#scripts) | 16 | 0 | 0 | 0 | 3 |
| [semantic](#semantic) | 0 | 0 | 0 | 0 | 1 |
| [student_profile](#student_profile) | 16 | 18 | 5 | 0 | 0 |
| [tasks](#tasks) | 1 | 1 | 1 | 0 | 0 |
| [version](#version) | 0 | 0 | 0 | 0 | 1 |
| [web](#web) | 10 | 2 | 1 | 0 | 2 |
| [worker](#worker) | 1 | 0 | 0 | 0 | 2 |

## activity

### activity 的数据

| 编号 | 作用 | 形式 | 谁写 | 谁读 |
|---|---|---|---|---|
| `event` | 业务事件的投递记录，触发策略用 | 表 | activity | ps |

## application

### application 的入口

| 编号 | 作用 | 形式 | 谁能触发 | 输入 | 位置 |
|---|---|---|---|---|---|
| `abandon_application` | 记录放弃 | POST /applications/{id}/abandon | 顾问 | id | application.api.mount.abandon_application |
| `acknowledge_requirement_changes` | 知悉要求变化 | POST /applications/{id}/acknowledge-requirement-changes | 顾问 | id、seen_until | application.api.mount.acknowledge_requirement_changes |
| `applicant_type_impact` | 改学生身份前列出受影响的申请，适用与否按业务事实“适用于该学生”求值，不写入 | GET /students/{id}/applicant-type-impact | 顾问、主管 | id、applicant_type | application.api.mount.applicant_type_impact |
| `application_detail` | 申请详情 | GET /applications/{id} | 顾问、主管 | id | application.api.mount.application_detail |
| `application_list` | 申请列表 | GET /applications | 顾问、主管 | student、status、unsubmitted、mine、order | application.api.mount.application_list |
| `change_target_round` | 改选目标批次 | POST /applications/{id}/change-target-round | 顾问 | id、target_round | application.api.mount.change_target_round |
| `correct_submitted` | 改正递交记录 | POST /applications/{id}/correct-submitted | 顾问 | id、reason | application.api.mount.correct_submitted |
| `mark_other_materials_final` | 标记其他材料已定稿 | POST /applications/{id}/mark-other-materials-final | 顾问 | id | application.api.mount.mark_other_materials_final |
| `record_checklist_confirmation` | 记录清单项确认 | POST /applications/{id}/checklist-confirmations | 顾问 | id、items、confirmed_on | application.api.mount.record_checklist_confirmation |
| `record_intention` | 记录选择意向 | POST /programs/{id}/applications | 顾问 | id、student、season、selected_stream、target_round | application.api.mount.record_intention |
| `record_submitted` | 记录已递交 | POST /applications/{id}/record-submitted | 顾问 | id | application.api.mount.record_submitted |
| `replace_checklist_material` | 更换清单项材料 | POST /checklist-items/{id}/replace-material | 顾问 | id | application.api.mount.replace_checklist_material |
| `restore_application` | 恢复申请 | POST /applications/{id}/restore | 顾问 | id | application.api.mount.restore_application |
| `send_checklist` | 发出申请材料清单 | POST /applications/{id}/send-checklist | 顾问 | id、left_out | application.api.mount.send_checklist |
| `undo_checklist_confirmation` | 撤销清单项确认 | POST /checklist-items/{id}/undo-confirmation | 顾问 | id | application.api.mount.undo_checklist_confirmation |
| `unmark_other_materials_final` | 撤销其他材料已定稿 | POST /applications/{id}/unmark-other-materials-final | 顾问 | id | application.api.mount.unmark_other_materials_final |

### application 的处理

| 编号 | 作用 | 形式 | 由谁引起 | 读 | 写 | 位置 |
|---|---|---|---|---|---|---|
| `act.apply.abandon_application` | 记录放弃 | 业务活动 | 接口 abandon_application | — | application | application.register.<lambda> |
| `act.apply.acknowledge_requirement_changes` | 知悉要求变化 | 业务活动 | 接口 acknowledge_requirement_changes | application、requirement_change | application | application.register.acknowledge_changes |
| `act.apply.change_target_round` | 改选目标批次 | 业务活动 | 接口 change_target_round | application、application_round | application | application.register.change_round |
| `act.apply.correct_submitted` | 改正递交记录 | 业务活动 | 接口 correct_submitted | — | application、application_submit_correction | application.register.correct_submitted |
| `act.apply.mark_other_materials_final` | 标记其他材料已定稿 | 业务活动 | 接口 mark_other_materials_final | — | application | application.register.mark_final |
| `act.apply.record_checklist_confirmation` | 记录清单项确认 | 业务活动 | 接口 record_checklist_confirmation | checklist_item、material_checklist | checklist_item | application.register.record_confirmation |
| `act.apply.record_intention` | 记录选择意向 | 业务活动 | 接口 record_intention | application_round、program_requirement、student | application | application.register.record_intention |
| `act.apply.record_submitted` | 记录已递交 | 业务活动 | 接口 record_submitted | — | application | application.register.<lambda> |
| `act.apply.refresh_checklist_ps` | 更新清单中的 PS 项 | 业务活动 | 策略 PS 版本变化即更新清单 | checklist_item、material_checklist、ps_document、ps_version | checklist_item | application.register.refresh_ps |
| `act.apply.replace_checklist_material` | 更换清单项材料 | 业务活动 | 接口 replace_checklist_material | — | checklist_item | application.register.replace_material |
| `act.apply.restore_application` | 恢复申请 | 业务活动 | 接口 restore_application | application、background_fact、manual_correction、requirement_change | application | application.register.restore |
| `act.apply.send_checklist` | 发出申请材料清单 | 业务活动 | 接口 send_checklist | application、ps_document、ps_version、requirement_material | checklist_item | application.register.send_checklist |
| `act.apply.undo_checklist_confirmation` | 撤销清单项确认 | 业务活动 | 接口 undo_checklist_confirmation | — | checklist_item | application.register.undo_confirmation |
| `act.apply.unmark_other_materials_final` | 撤销其他材料已定稿 | 业务活动 | 接口 unmark_other_materials_final | — | application | application.register.unmark_final |
| `applicant_type_impact` | 学生身份改为另一种时受影响的申请（模块设计第 3 节）：只读，不改申请 | 查询 | 接口 applicant_type_impact | application、application_round、program、school、student | — | application.queries.register.applicant_type_impact |
| `application_card` | 一个申请的状态、材料和下一步，供其他查询和对话使用 | 查询 | application.views 使用、ps.queries 使用 | application、application_round、checklist_item、material_checklist、program、ps_version、school、student | — | application.queries.register.one |
| `application_detail` | 申请详情 | 查询 | 接口 application_detail | application、application_round、application_submit_correction、checklist_item、material_checklist、program、ps_version、requirement_change、requirement_item_source、requirement_material、school、student | — | application.queries.register.detail |
| `application_items` | 工作台：申请材料清单已发出、还有项没得到客户确认的；适用的要求有还没知悉的变化的 | 查询 | 工作台：application | application、application_round、checklist_item、material_checklist、program、ps_version、requirement_change、school | — | application.queries.register.items |
| `application_list` | 申请列表 | 查询 | 接口 application_list | application、application_round、checklist_item、material_checklist、program、ps_version、school、student | — | application.queries.register.application_list |
| `application_summaries` | 学生详情中的申请，每条与申请列表相同 | 查询 | student_profile.views 使用 | — | — | application.views.register.summaries |
| `unsubmitted_applications` | 还没递交的申请，供各模块的工作台事项 | 查询 | ps.queries 使用 | application、application_round、program、school | — | application.queries.register.unsubmitted_applications |

### application 的数据

| 编号 | 作用 | 形式 | 谁写 | 谁读 |
|---|---|---|---|---|
| `application` | 申请 | 表 | application | program_knowledge、ps、student_profile |
| `application_submit_correction` | 递交记录改正 | 表 | application | — |
| `checklist_item` | 清单项 | 表 | application | — |
| `material_checklist` | 申请材料清单 | 表 | application | — |

## ask_ai

### ask_ai 的入口

| 编号 | 作用 | 形式 | 谁能触发 | 输入 | 位置 |
|---|---|---|---|---|---|
| `answer_events` | 断线后接着接收回答 | GET /conversations/{id}/messages/{message_id}/events | 顾问 | id、message_id、after | ask_ai.api.mount.after_disconnect |
| `ask` | 提问 | POST /conversations/{id}/messages | 顾问 | id、question、focus、filters、idempotency_key | ask_ai.api.mount.send |
| `conversation_compaction` | 查看较早问答压缩后的内容 | GET /conversations/{id}/compactions/{compaction_id} | 顾问 | id、compaction_id | ask_ai.api.mount.compacted |
| `conversation_messages` | 会话中的问答 | GET /conversations/{id}/messages | 顾问 | id | ask_ai.api.mount.messages |
| `create_conversation` | 新建会话 | POST /conversations | 顾问 | focus | ask_ai.api.mount.create_conversation |
| `hide_conversation` | 从列表中去掉会话 | DELETE /conversations/{id} | 顾问 | id | ask_ai.api.mount.hide_conversation |
| `list_conversations` | 自己的会话列表 | GET /conversations | 顾问 | — | ask_ai.api.mount.list_conversations |
| `locate_instance` | 从对话打开对象所在的页面 | GET /instances/{object}/{id}/home | 顾问 | object、id、pages | ask_ai.api.mount.locate |
| `recheck_answer` | 改正后用原来的问题再问一次 | POST /runs/{id}/recheck | 运营 | id | ask_ai.api.mount.recheck |
| `rerun_answer` | 重新回答失败的一问 | POST /conversations/{id}/messages/{message_id}/rerun | 顾问 | id、message_id | ask_ai.api.mount.rerun |
| `resume_answer` | 从失败的步骤继续回答 | POST /conversations/{id}/messages/{message_id}/resume | 顾问 | id、message_id | ask_ai.api.mount.resume |
| `save_focus` | 保存会话的当前对象 | PUT /conversations/{id}/focus | 顾问 | id、focus | ask_ai.api.mount.save_focus |
| `stop_answer` | 停止正在生成的回答 | POST /conversations/{id}/messages/{message_id}/stop | 顾问 | id、message_id | ask_ai.api.mount.stop |

### ask_ai 的处理

| 编号 | 作用 | 形式 | 由谁引起 | 读 | 写 | 位置 |
|---|---|---|---|---|---|---|
| `conversation_compaction` | 查看较早问答压缩后的内容 | 查询 | 接口 conversation_compaction | conversation、conversation_compaction | — | ask_ai.api.mount.conversation_compaction |
| `conversation_list` | 自己的会话，最近更新的在前 | 查询 | ask_ai.api 使用 | conversation、conversation_message | — | ask_ai.api.mount.conversation_list |
| `conversation_messages` | 会话中的问答 | 查询 | 接口 conversation_messages | conversation、conversation_compaction、conversation_message、run、run_evaluation | — | ask_ai.api.mount.message_list |

### ask_ai 的数据

| 编号 | 作用 | 形式 | 谁写 | 谁读 |
|---|---|---|---|---|
| `ask` | 正在生成的回答的事件，断线后据此接着接收 | Redis | ask_ai | — |
| `conversation` | 问 AI 的会话 | 表 | ask_ai | observe |
| `conversation_compaction` | 会话中较早问答的压缩结果 | 表 | ask_ai | observe |
| `conversation_message` | 会话中的问答 | 表 | ask_ai | observe |

## auth

### auth 的数据

| 编号 | 作用 | 形式 | 谁写 | 谁读 |
|---|---|---|---|---|
| `account_change` | 账号的变更记录（角色、停用、恢复、重置密码） | 表 | auth | — |
| `app_user` | 登录账号 | 表 | auth | ask_ai、mask、observe、student_profile、worker |
| `session` | 登录会话和角色，免去每次查数据库 | Redis | auth | — |
| `user_session` | 登录会话 | 表 | auth | — |

### auth 的配置

| 编号 | 作用 | 形式 | 谁能改 | 谁读 |
|---|---|---|---|---|
| `config/permissions.yaml` | 权限点、角色和授权 | 文件 | 开发人员，随代码发布 | auth、gate |

## calendar_day

### calendar_day 的配置

| 编号 | 作用 | 形式 | 谁能改 | 谁读 |
|---|---|---|---|---|
| `APP_TIMEZONE` | 计算日期用的时区 | 环境变量 | 部署人员 | calendar_day |

## control

### control 的入口

| 编号 | 作用 | 形式 | 谁能触发 | 输入 | 位置 |
|---|---|---|---|---|---|
| `expire_drafts` | 删除处理完满保存期的草稿内容 | 定时：每天 | 系统 | — | control.expirer.run |

### control 的处理

| 编号 | 作用 | 形式 | 由谁引起 | 读 | 写 | 位置 |
|---|---|---|---|---|---|---|
| `expire_drafts` | 删除处理完满保存期的草稿内容 | 后台任务 | 每天 | — | control_draft | control.expirer.run |

### control 的数据

| 编号 | 作用 | 形式 | 谁写 | 谁读 |
|---|---|---|---|---|
| `control_draft` | 等人确认的 AI 结果，确认后才写入业务表 | 表 | control | — |

## db

### db 的入口

| 编号 | 作用 | 形式 | 谁能触发 | 输入 | 位置 |
|---|---|---|---|---|---|
| `server/db/migrate.py` | 按文件名顺序执行 migrations/ 下的 SQL，已执行的记在 schema_migrations 中，重复执行无副作用 | 命令 | 部署和开发人员 | — | server/db/migrate.py |
| `server/db/release.py` | 发布时对数据库做的事（deployment.md 第 3、4 节）：标明环境、迁移、建立程序账号并授权 | 命令 | 部署和开发人员 | — | server/db/release.py |

### db 的配置

| 编号 | 作用 | 形式 | 谁能改 | 谁读 |
|---|---|---|---|---|
| `APP_DB_PASSWORD` | 程序账号的密码，发布时设置 | 环境变量 | 部署人员 | db |
| `APP_DB_USER` | 发布时建立并授权的程序账号 | 环境变量 | 部署人员 | db |
| `APP_ENV` | 环境名称，测试和生产用来互相识别，防止连错数据库 | 环境变量 | 部署人员 | db、environment |
| `DATABASE_URL` | 数据库地址 | 环境变量 | 部署人员 | db、environment、main、program_knowledge |
| `OWNER_DATABASE_URL` | 发布时迁移和授权用的所有者账号，程序不使用 | 环境变量 | 部署人员 | db |

## files

### files 的入口

| 编号 | 作用 | 形式 | 谁能触发 | 输入 | 位置 |
|---|---|---|---|---|---|
| `expire_files` | 删除上传满保存期、没有用到的文件 | 定时：每天 | 系统 | — | files.expirer.run |
| `file_content` | 下载原始文件 | GET /files/{id}/content | 顾问、主管 | id | files.api.mount.file_content |
| `file_detail` | 文件的解析进度和读出的文字 | GET /files/{id} | 顾问、主管 | id | files.api.mount.file_detail |
| `server/files/ocr.py` | OCR 适配（files.md 第 3 节；引擎按样本比较选定 RapidOCR 小模型，Q-239，比较见 lab/ocr-compare/） | 命令 | 部署和开发人员 | — | server/files/ocr.py |
| `server/files/reader.py` | 读取 PDF、Word 的文字层和扫描图（files.md 第 3 节） | 命令 | 部署和开发人员 | — | server/files/reader.py |
| `upload_file` | 上传原始文件，之后由业务活动引用 | POST /files | 顾问 | name、vision | files.api.mount.upload_file |

### files 的处理

| 编号 | 作用 | 形式 | 由谁引起 | 读 | 写 | 位置 |
|---|---|---|---|---|---|---|
| `expire_files` | 删除上传满保存期、没有用到的文件 | 后台任务 | 每天 | task | stored_file | files.expirer.run |
| `file_content` | 下载原始文件 | 查询 | 接口 file_content | stored_file | — | files.api.mount.content |
| `file_detail` | 文件的解析进度和读出的文字 | 查询 | 接口 file_detail | stored_file、task | — | files.api.mount.detail |
| `file_parse` | 解析上传的文件，读出文字 | 后台任务 | 登记的任务 | — | stored_file | files.handler.finish |
| `file_remove` | 删除不再有记录的磁盘文件 | 后台任务 | 登记的任务 | stored_file | — | files.remover.remove |

### files 的数据

| 编号 | 作用 | 形式 | 谁写 | 谁读 |
|---|---|---|---|---|
| `files` | 上传的原始文件 | 数据盘目录 | files | — |
| `stored_file` | 上传文件的元数据，文件存在数据盘 | 表 | files | observe、ps、student_profile |

### files 的配置

| 编号 | 作用 | 形式 | 谁能改 | 谁读 |
|---|---|---|---|---|
| `FILES_MAX_BYTES` | 上传文件的大小上限 | 环境变量 | 部署人员 | files |
| `FILES_MAX_GARBLED` | 乱码比例高于它时改用 OCR | 环境变量 | 部署人员 | files |
| `FILES_MIN_CHARS` | 读出的字数低于它时改用 OCR | 环境变量 | 部署人员 | files |
| `FILES_PARSE_MEMORY_MB` | 解析子进程的内存上限 | 环境变量 | 部署人员 | files |
| `FILES_PARSE_SECONDS` | 解析一个文件的时限 | 环境变量 | 部署人员 | files |
| `OCR_ENGINE` | 使用的 OCR 引擎；没有配置时跳过这一步 | 环境变量 | 部署人员 | files |
| `OCR_MIN_SCORE` | 识别的可信度低于它时，同样转由大模型看图 | 环境变量 | 部署人员 | files |
| `OCR_MIN_TEXT_PX` | 文字高度低于它时认为识别不可靠，转由大模型看图 | 环境变量 | 部署人员 | files |
| `OCR_THREADS` | OCR 使用的线程数 | 环境变量 | 部署人员 | files |

## gate

### gate 的配置

| 编号 | 作用 | 形式 | 谁能改 | 谁读 |
|---|---|---|---|---|
| `config/outbound-hosts.txt` | 允许访问的外部主机 | 文件 | 开发人员，随代码发布 | gate |

## keep

### keep 的配置

| 编号 | 作用 | 形式 | 谁能改 | 谁读 |
|---|---|---|---|---|
| `RUN_KEEP_DAYS` | 运行内容、任务和草稿的内容、没有用到的文件的保存天数 | 环境变量 | 部署人员 | keep |

## llm

### llm 的数据

| 编号 | 作用 | 形式 | 谁写 | 谁读 |
|---|---|---|---|---|
| `llm_call` | 大模型调用的用量和费用 | 表 | llm | ask_ai、observe |

### llm 的出口

| 位置 | 作用 | 发给谁 | 失败怎样处理 |
|---|---|---|---|
| `llm` | 调用大模型 | 境内的大模型 API，内容已去标识并把名称换成代号 | 按类型重试，仍失败的记为失败并告诉使用者 |

### llm 的配置

| 编号 | 作用 | 形式 | 谁能改 | 谁读 |
|---|---|---|---|---|
| `LLM_ALERT` | 每月费用的告警线 | 环境变量 | 部署人员 | llm |
| `LLM_API_KEY` | 大模型 API 的密钥，不写入日志 | 环境变量 | 部署人员 | llm |
| `LLM_BASE_URL` | 大模型 API 的地址 | 环境变量 | 部署人员 | llm |
| `LLM_CONTEXT` | 模型一次能读的长度，据此决定何时压缩 | 环境变量 | 部署人员 | llm |
| `LLM_MODEL` | 缺省使用的模型 | 环境变量 | 部署人员 | llm |
| `LLM_MODEL_` | 后接任务类别，指定这一类使用的模型 | 环境变量 | 部署人员 | llm |
| `LLM_PRICE_IN` | 输入的单价，计算费用用 | 环境变量 | 部署人员 | llm |
| `LLM_PRICE_IN_CACHED` | 命中缓存的输入的单价 | 环境变量 | 部署人员 | llm |
| `LLM_PRICE_OUT` | 输出的单价 | 环境变量 | 部署人员 | llm |
| `LLM_PRICE_PERIODS` | 分时段的折扣 | 环境变量 | 部署人员 | llm |
| `LLM_SILENCE` | 流式调用多久没有内容就算中断 | 环境变量 | 部署人员 | llm |
| `LLM_TIMEOUT` | 结构化调用的时限 | 环境变量 | 部署人员 | llm |

## main

### main 的配置

| 编号 | 作用 | 形式 | 谁能改 | 谁读 |
|---|---|---|---|---|
| `DATA_DIR` | 上传文件和官网页面的存放目录 | 环境变量 | 部署人员 | main |
| `MODEL_VERSION` | 构建镜像时写入的模型版本，启动时与投影核对；没有配置时不核对 | 环境变量 | 部署人员 | main |

## notify

### notify 的入口

| 编号 | 作用 | 形式 | 谁能触发 | 输入 | 位置 |
|---|---|---|---|---|---|
| `changes` | 数据变化通知，页面据此重新查询 | GET /changes | 顾问 | — | notify.api.mount.changes |

### notify 的数据

| 编号 | 作用 | 形式 | 谁写 | 谁读 |
|---|---|---|---|---|
| `changes` | 数据变化通知的频道 | Redis | notify | — |

## observe

### observe 的入口

| 编号 | 作用 | 形式 | 谁能触发 | 输入 | 位置 |
|---|---|---|---|---|---|
| `attribution_list` | 答错的回答及其处理状态 | GET /attributions | 运营 | — | observe.api.mount.attribution_list |
| `evaluate_run` | 抽查一次回答的对错 | POST /runs/{id}/evaluation | 运营 | id、passed、note | observe.api.mount.evaluate |
| `expire_runs` | 删除满保存期的运行内容，只留数字 | 定时：每天 | 系统 | — | observe.retention.handler.run |
| `explain_lookup` | 一次运行没有找到某个定义的原因和改法 | GET /runs/{id}/lookup | 运营 | id、want | observe.api.mount.explain_lookup |
| `find_definitions` | 归因时查找应该找到的定义 | GET /definitions | 运营 | q | observe.api.mount.find_definitions |
| `get_run` | 一次运行的详情 | GET /runs/{id} | 运营 | id | observe.api.mount.get_run |
| `list_runs` | 运行记录列表 | GET /runs | 运营 | view、kind、activity、model_version、since、until、min_cost、type、batch、sort | observe.api.mount.list_runs |
| `mark_fixed` | 标为已改正，或撤销 | POST /runs/{id}/fix | 运营 | id、fixed、change | observe.api.mount.mark_fixed |
| `mark_run_wrong` | 标记“答错了” | POST /runs/{id}/feedback | 顾问 | id、note | observe.api.mount.mark_wrong |
| `my_feedback` | 自己标过“答错了”的回答后来怎样了 | GET /my-feedback | 顾问 | — | observe.api.mount.my_feedback |
| `notice_list` | 需要运营处理的事 | GET /notices | 运营 | — | observe.api.mount.notice_list |
| `question_stats` | 各类问题的提问数、耗时、费用和答不了的原因 | GET /questions | 运营 | since、until | observe.api.mount.question_stats |
| `reveal_run_actor` | 查看运行原文和顾问身份，留访问记录 | POST /runs/{id}/reveal-advisor | 运营 | id、reason | observe.api.mount.reveal |
| `review_repeat` | 前后两问相似时，写明前一问缺什么，或是正常追问 | PUT /runs/{id}/repeat | 运营 | id、handling | observe.api.mount.review_repeat |
| `run_thread` | 一次运行所在的整段对话，只读 | GET /runs/{id}/thread | 运营 | id | observe.api.mount.run_thread |
| `save_attribution` | 确认答错的原因停在哪一层，或归入同类 | PUT /runs/{id}/attribution | 运营 | id、layer、topic、impact、note、same_as、want | observe.api.mount.save_attribution |
| `save_exam` | 确认考题的标准答案 | PUT /runs/{id}/exam | 运营 | id、question、behavior、conclusion、must、must_not、variants、settled | observe.api.mount.save_exam |

### observe 的处理

| 编号 | 作用 | 形式 | 由谁引起 | 读 | 写 | 位置 |
|---|---|---|---|---|---|---|
| `attribution_list` | 答错的回答及其处理状态 | 查询 | 接口 attribution_list | exam_case、run、run_attribution、run_evaluation | — | observe.stats.register.attribution_list |
| `draft_attribution` | 由大模型起草答错的原因和考题，等人确认 | 后台任务 | 登记的任务 | — | run_attribution | observe.draft.handler.run |
| `expire_runs` | 删除满保存期的运行内容，只留数字 | 后台任务 | 每天 | — | run、run_attribution、run_evaluation、run_step | observe.retention.handler.run |
| `my_feedback` | 自己标过“答错了”的，后来怎样了；不给运行过程和费用 | 查询 | 接口 my_feedback | conversation_message、run、run_evaluation | — | observe.stats.register.my_feedback |
| `notice_list` | 需要运营处理的事 | 查询 | 接口 notice_list | llm_call、run | — | observe.stats.register.notice_list |
| `question_stats` | 各类问题的提问数、耗时、费用和答不了的原因 | 查询 | 接口 question_stats | conversation_message、llm_call、repeat_review、run | — | observe.stats.register.question_stats |
| `run_detail` | 一次运行的详情，名称为代号 | 查询 | observe.api 使用 | conversation、conversation_message、exam_case、llm_call、llm_prompt、run、run_attribution、run_evaluation、run_step、stored_file | — | observe.queries.register.run_detail |
| `run_list` | 运行记录的列表，按条件筛选 | 查询 | observe.api 使用 | conversation、conversation_message、llm_call、run、run_evaluation、stored_file | — | observe.queries.register.run_list |
| `run_thread` | 一次运行所在的整段对话，只读 | 查询 | 接口 run_thread | conversation_compaction、conversation_message、llm_call、run、run_step | — | observe.stats.register.run_thread |

### observe 的数据

| 编号 | 作用 | 形式 | 谁写 | 谁读 |
|---|---|---|---|---|
| `exam_case` | 由答错的运行写成的考题 | 表 | observe | — |
| `llm_prompt` | 发给大模型的系统提示和工具定义的全文 | 表 | observe | — |
| `repeat_review` | 前后两问相似时，运营查看后的处理 | 表 | observe | — |
| `run` | 运行记录 | 表 | observe | ask_ai、student_profile |
| `run_access` | 查看运行原文和顾问身份的访问记录 | 表 | observe | — |
| `run_attribution` | 答错的运行停在哪一层、怎样改正 | 表 | observe | — |
| `run_evaluation` | 对运行的评价，包括“答错了”、抽查和程序检查 | 表 | observe | ask_ai |
| `run_step` | 问 AI 每一步的输入、输出和状态，用于继续和排查 | 表 | observe | ask_ai |

### observe 的配置

| 编号 | 作用 | 形式 | 谁能改 | 谁读 |
|---|---|---|---|---|
| `config/ask-limits.yaml` | 问 AI 各类问题的耗时和费用标准 | 文件 | 开发人员，随代码发布 | observe |

## page_store

### page_store 的数据

| 编号 | 作用 | 形式 | 谁写 | 谁读 |
|---|---|---|---|---|
| `site` | 抓取到的官网页面 | 数据盘目录 | page_store | — |
| `site_snapshot` | 抓取到的官网页面和抓取结果 | 表 | page_store | program_knowledge |

## program_knowledge

### program_knowledge 的入口

| 编号 | 作用 | 形式 | 谁能触发 | 输入 | 位置 |
|---|---|---|---|---|---|
| `confirm_conflict` | 人工确认冲突 | POST /conflicts/{id}/confirm | 顾问 | id、value | program_knowledge.api.mount.confirm_conflict |
| `pending_causes` | 没能从官网取得、又不归顾问处理的要求，按学校和原因合并，给运营看 | GET /pending-causes | 运营 | — | program_knowledge.api.mount.pending_causes |
| `pol.apply.monthly_sync` | 每月同步官网 | 定时：monthly | 系统 | — | tasks.schedule_due |
| `program_detail` | 项目详情 | GET /programs/{id} | 顾问、主管 | id | program_knowledge.api.mount.program_detail |
| `program_list` | 项目列表 | GET /programs | 顾问、主管 | country、school、college、name、closed | program_knowledge.api.mount.program_list |
| `record_manual_correction` | 录入手动修正 | POST /requirements/{id}/manual-corrections | 顾问 | id、item、value | program_knowledge.api.mount.record_manual_correction |
| `request_resync` | 重新同步官网 | POST /programs/resync | 顾问 | — | program_knowledge.api.mount.request_resync |
| `server/program_knowledge/coverage.py` | 覆盖报告（模块设计 2.0 观测，Q-251）：一次同步之后，按学校统计取页结果、各要求项的结论、待核对原因 | 命令 | 部署和开发人员 | — | server/program_knowledge/coverage.py |
| `sync_progress` | 最近一次同步的进度，由任务记录得出，页面显示用 | GET /programs/sync | 顾问、主管 | — | program_knowledge.api.mount.sync_progress |
| `verify_ai_requirement` | 核对 AI 抽取的要求 | POST /requirements/{id}/verify | 顾问 | id、fixes | program_knowledge.api.mount.verify_ai_requirement |
| `verify_requirement_item` | 核对单项要求 | POST /requirements/{id}/pending-items/verify | 顾问 | id、item、mode、value、page | program_knowledge.api.mount.verify_requirement_item |

### program_knowledge 的处理

| 编号 | 作用 | 形式 | 由谁引起 | 读 | 写 | 位置 |
|---|---|---|---|---|---|---|
| `act.apply.ai_extract_requirement` | AI 抽取项目要求 | 业务活动 | 由 program_knowledge 发起 | program、program_requirement、program_stream、school、school_source_policy | application_round、document_requirement、language_score_requirement、min_condition_item、pending_requirement_item、program、program_requirement、program_stream、requirement_item_source、requirement_material、school、school_source_policy | program_knowledge.sync.register.extract |
| `act.apply.confirm_conflict` | 人工确认冲突 | 业务活动 | 接口 confirm_conflict | manual_correction、program_requirement、requirement_conflict | manual_correction、program_requirement、requirement_conflict | program_knowledge.register.confirm |
| `act.apply.query_requirement` | 查询项目要求 | 业务活动 | 策略 发现新项目即查官网 | program、program_requirement、program_stream、school、school_source_policy | application_round、document_requirement、language_score_requirement、min_condition_item、pending_requirement_item、program、program_requirement、program_stream、requirement_item_source、requirement_material、school、school_source_policy | program_knowledge.sync.register.query |
| `act.apply.record_manual_correction` | 录入手动修正 | 业务活动 | 接口 record_manual_correction | manual_correction、pending_requirement_item、program_requirement | manual_correction、program_requirement | program_knowledge.register.correct |
| `act.apply.request_resync` | 重新同步官网 | 业务活动 | 接口 request_resync | — | — | program_knowledge.register.<lambda> |
| `act.apply.sync_official_site` | 月度同步官网 | 业务活动 | 策略 每月同步官网、策略 按顾问要求同步 | application_round、manual_correction、min_condition_item、pending_requirement_item、program、program_requirement、requirement_change、requirement_conflict、requirement_item_source、requirement_material、school、school_source_policy | application_round、document_requirement、language_score_requirement、min_condition_item、pending_requirement_item、program、program_requirement、requirement_change、requirement_conflict、requirement_item_source、requirement_material、school、school_source_policy | program_knowledge.sync.register.sync |
| `act.apply.verify_ai_requirement` | 核对 AI 抽取的要求 | 业务活动 | 接口 verify_ai_requirement | application、application_round、program、program_requirement、requirement_item_source、school | application_round、document_requirement、language_score_requirement、min_condition_item、program_requirement、requirement_item_source、requirement_material | program_knowledge.register.verify_ai |
| `act.apply.verify_requirement_item` | 核对单项要求 | 业务活动 | 接口 verify_requirement_item | application、application_round、manual_correction、pending_requirement_item、program、program_requirement、requirement_item_source、school | application_round、document_requirement、language_score_requirement、min_condition_item、program_requirement、requirement_conflict、requirement_item_source、requirement_material | program_knowledge.register.verify_item |
| `ext.apply.ai_extract_requirement` | AI 抽取项目要求 | 扩展点 | AI 抽取项目要求、月度同步官网 | — | — | program_knowledge.extracted.extension.run |
| `ext.apply.site_list` | 读取项目列表 | 扩展点 | 月度同步官网 | — | — | program_knowledge.site.extensions.site_list |
| `ext.apply.site_parser` | 取得项目要求 | 扩展点 | 查询项目要求、月度同步官网 | — | — | program_knowledge.site.extensions.site_parser |
| `pending_causes` | 没能从官网取得、又不归顾问处理的要求，按学校和原因合并，给运营看 | 查询 | 接口 pending_causes | pending_requirement_item、program、program_requirement、school | — | program_knowledge.queries.register.causes |
| `program_detail` | 项目详情 | 查询 | 接口 program_detail | program、program_requirement、program_stream、school | — | program_knowledge.queries.register.detail |
| `program_items` | 工作台：待核对的要求、与官网冲突的手动修正和取不到的项目 | 查询 | 工作台：program_knowledge | application、pending_requirement_item、program、program_requirement、requirement_conflict、school、task | — | program_knowledge.queries.register.items |
| `program_list` | 项目列表 | 查询 | 接口 program_list | application_round、pending_requirement_item、program、program_requirement、school | — | program_knowledge.queries.register.programs |
| `requirement_item_names` | 要求项的编号对应的名称 | 查询 | application.queries 使用、application.views 使用 | — | — | program_knowledge.queries.register.names |
| `sync_progress` | 最近一次同步的进度，由任务记录得出，页面显示用 | 查询 | 接口 sync_progress | program、school、task | — | program_knowledge.queries.register.progress |

### program_knowledge 的数据

| 编号 | 作用 | 形式 | 谁写 | 谁读 |
|---|---|---|---|---|
| `ai-extract` | AI 抽取的答案，页面没变的不重复问 | 数据盘目录 | program_knowledge | — |
| `application_round` | 申请批次 | 表 | program_knowledge | application |
| `document_requirement` | 文书要求 | 表 | program_knowledge | — |
| `language_score_requirement` | 语言成绩要求 | 表 | program_knowledge | — |
| `manual_correction` | 手动修正记录 | 表 | program_knowledge | application |
| `min_condition_item` | 最低申请条件项 | 表 | program_knowledge | — |
| `pending_requirement_item` | 待核对项 | 表 | program_knowledge | — |
| `program` | 申请项目 | 表 | program_knowledge | application |
| `program_requirement` | 项目要求 | 表 | program_knowledge | application、ps |
| `program_stream` | 业务对象的列表或结论 | 表 | program_knowledge | — |
| `requirement_change` | 差异记录 | 表 | program_knowledge | application |
| `requirement_conflict` | 冲突记录 | 表 | program_knowledge | — |
| `requirement_item_source` | 要求项出处 | 表 | program_knowledge | application |
| `requirement_material` | 材料要求 | 表 | program_knowledge | application |
| `school` | 学校 | 表 | program_knowledge | application |
| `school_source_policy` | 学校来源策略 | 表 | program_knowledge | — |

### program_knowledge 的出口

| 位置 | 作用 | 发给谁 | 失败怎样处理 |
|---|---|---|---|
| `program_knowledge` | 抓取学校官网的公开页面 | 学校配置中允许的官网主机，不带任何身份信息 | 重试 2 次，仍失败的记入待核对 |

### program_knowledge 的配置

| 编号 | 作用 | 形式 | 谁能改 | 谁读 |
|---|---|---|---|---|
| `SSL_CERT_DIR` | 同上，目录形式 | 环境变量 | 部署人员 | program_knowledge |
| `SSL_CERT_FILE` | 核验官网证书用的根证书文件；没有配置时用操作系统的 | 环境变量 | 部署人员 | program_knowledge |
| `config/legacy-tls-hosts.txt` | 只支持旧式 TLS 的官网主机 | 文件 | 开发人员，随代码发布 | program_knowledge |
| `config/schools` | 各学校官网的页面地址和解析规则 | 文件 | 开发人员，随代码发布 | program_knowledge |

## ps

### ps 的入口

| 编号 | 作用 | 形式 | 谁能触发 | 输入 | 位置 |
|---|---|---|---|---|---|
| `ps_of_application` | 申请的 PS | GET /applications/{id}/ps | 顾问、主管 | id | ps.api.mount.ps_of_application |
| `ps_preview` | 上传稿件前预览切分和计数，不写入 | POST /applications/{id}/ps/previews | 顾问、主管 | id、body | ps.api.mount.ps_preview |
| `ps_version_detail` | PS 版本详情 | GET /ps-versions/{id} | 顾问、主管 | id | ps.api.mount.ps_version_detail |
| `ps_version_diff` | 两稿的文字差异，页面比较用 | GET /ps-versions/{id}/diff | 顾问、主管 | id、against | ps.api.mount.ps_version_diff |
| `record_final_confirmation` | 记录学生最终确认 | POST /ps-versions/{id}/record-final-confirmation | 顾问 | id | ps.api.mount.record_final_confirmation |
| `record_student_review` | 记录学生核对确认 | POST /ps-versions/{id}/record-student-review | 顾问 | id、reviewed_on | ps.api.mount.record_student_review |
| `undo_final_confirmation` | 撤销学生最终确认 | POST /ps-versions/{id}/undo-final-confirmation | 顾问 | id | ps.api.mount.undo_final_confirmation |
| `undo_student_review` | 撤销学生核对确认 | POST /ps-versions/{id}/undo-student-review | 顾问 | id | ps.api.mount.undo_student_review |
| `upload_manual_draft` | 上传手动稿件 | POST /applications/{id}/ps/manual-drafts | 顾问 | id、body、answers、file | ps.api.mount.upload.handler |
| `upload_student_edit` | 上传学生自改稿 | POST /applications/{id}/ps/student-edits | 顾问 | id、body、answers、file | ps.api.mount.upload.handler |

### ps 的处理

| 编号 | 作用 | 形式 | 由谁引起 | 读 | 写 | 位置 |
|---|---|---|---|---|---|---|
| `act.apply.check_ps` | 检查 PS | 业务活动 | 策略 计数即检查 | — | fact_ps_over_limit、ps_version | ps.register.<lambda> |
| `act.apply.recheck_ps` | 重新检查 PS | 业务活动 | 策略 长度要求变化即重新检查 | — | fact_ps_over_limit、ps_version | ps.register.<lambda> |
| `act.apply.record_final_confirmation` | 记录学生最终确认 | 业务活动 | 接口 record_final_confirmation | — | ps_version | ps.register.<lambda> |
| `act.apply.record_student_review` | 记录学生核对确认 | 业务活动 | 接口 record_student_review | — | ps_version | ps.register.record_review |
| `act.apply.undo_final_confirmation` | 撤销学生最终确认 | 业务活动 | 接口 undo_final_confirmation | — | ps_version | ps.register.<lambda> |
| `act.apply.undo_student_review` | 撤销学生核对确认 | 业务活动 | 接口 undo_student_review | — | ps_version | ps.register.undo_review |
| `act.apply.upload_manual_draft` | 上传手动稿件 | 业务活动 | 接口 upload_manual_draft | application、ps_document、ps_version | ps_answer、ps_version | ps.register.upload |
| `act.apply.upload_student_edit` | 上传学生自改稿 | 业务活动 | 接口 upload_student_edit | application、ps_document、ps_version | ps_answer、ps_version | ps.register.upload |
| `current_draft` | 申请当前使用的稿件及其状态 | 查询 | application.queries 使用 | event、fact_ps_over_limit、ps_document、ps_version | — | ps.queries.register.draft |
| `ps_items` | 工作台：还没递交的申请中，当前稿件检查不合格（其中最终确认因此作废的另列）、合格而等学生定稿的 | 查询 | 工作台：ps | event、fact_ps_over_limit、ps_document、ps_version | — | ps.queries.register.items |
| `ps_of_application` | 申请的 PS | 查询 | 接口 ps_of_application | ps_document、ps_version | — | ps.queries.register.of_application |
| `ps_version_detail` | PS 版本详情 | 查询 | 接口 ps_version_detail | fact_ps_over_limit、ps_answer、ps_document、ps_version、stored_file | — | ps.queries.register.detail |
| `ps_version_diff` | 与另一版本的差异，按词比较；默认与上一版比 | 查询 | 接口 ps_version_diff | fact_ps_over_limit、ps_answer、ps_document、ps_version、stored_file | — | ps.queries.register.compare |

### ps 的数据

| 编号 | 作用 | 形式 | 谁写 | 谁读 |
|---|---|---|---|---|
| `fact_ps_over_limit` | 业务对象的列表或结论 | 表 | ps | — |
| `ps_answer` | PS 回答 | 表 | ps | — |
| `ps_document` | PS 稿件 | 表 | ps | application、student_profile |
| `ps_version` | PS 版本 | 表 | ps | application、student_profile |

## redis

### redis 的数据

| 编号 | 作用 | 形式 | 谁写 | 谁读 |
|---|---|---|---|---|
| `limit` | 登录失败次数、提问次数和大模型同时调用数的限制 | Redis | redis | — |

### redis 的配置

| 编号 | 作用 | 形式 | 谁能改 | 谁读 |
|---|---|---|---|---|
| `REDIS_URL` | Redis 地址；没有配置时不用缓存 | 环境变量 | 部署人员 | redis |

## scripts

### scripts 的入口

| 编号 | 作用 | 形式 | 谁能触发 | 输入 | 位置 |
|---|---|---|---|---|---|
| `scripts/account` | 管理登录账号（auth.md 第 7 节）：scripts/account create\|roles\|disable\|enable\|reset-password <登录名> [角色[,角色]] | 命令 | 部署和开发人员 | — | scripts/account |
| `scripts/accounts.py` | 账号管理（auth.md 第 7 节）：建账号、变更角色、停用、恢复、重置密码 | 命令 | 部署和开发人员 | — | scripts/accounts.py |
| `scripts/audit_official_sync.py` | 在一次性本地 PostgreSQL 库上验收官网同步（模块设计 2.0，Q-251）：走生产同一条管线（只用 HTTP）， | 命令 | 部署和开发人员 | — | scripts/audit_official_sync.py |
| `scripts/build_encoder.py` | 把向量模型转换成服务使用的格式（模块设计 semantic.md 5.3）： | 命令 | 部署和开发人员 | — | scripts/build_encoder.py |
| `scripts/check_leak.py` | 泄题检查（docs/design/architecture/overview.md 第 4 节）：答题方能看到的内容里不得出现金标 | 命令 | 部署和开发人员 | — | scripts/check_leak.py |
| `scripts/check_no_business.py` | 检查“读模型运行的代码”中没有业务内容（ADR 0003 第 1 节） | 命令 | 部署和开发人员 | — | scripts/check_no_business.py |
| `scripts/dev_ask_fake.py` | 本地走查问 AI 用：假模型 + 真实工具 + 开发库，不调用大模型、不产生费用 | 命令 | 部署和开发人员 | — | scripts/dev_ask_fake.py |
| `scripts/env` | 本机的测试环境与生产环境（architecture.md 第 8 节）： | 命令 | 部署和开发人员 | — | scripts/env |
| `scripts/environments.py` | 本机的测试环境与生产环境：各有自己的数据库、文件目录、账号、端口和进程，配置在 var/env/<环境>/（不入库） | 命令 | 部署和开发人员 | — | scripts/environments.py |
| `scripts/export_exams.py` | 导出确认过的考题（observe.md 3.4）：uv run python scripts/export_exams.py 目录 | 命令 | 部署和开发人员 | — | scripts/export_exams.py |
| `scripts/export_lookups.py` | 把归因中确认过的“没有查到定义”写成定义检索评测集的条目（语义服务设计 5.7）：uv run python scripts/export_lookups.py | 命令 | 部署和开发人员 | — | scripts/export_lookups.py |
| `scripts/gate` | 合入门禁：一条命令跑完全部检查，任一拦截即退出非零 | 命令 | 部署和开发人员 | — | scripts/gate |
| `scripts/gate.py` | 合入门禁 | 命令 | 部署和开发人员 | — | scripts/gate.py |
| `scripts/install-hooks` | 把合入门禁装进本地提交前钩子（本项目不接持续集成） | 命令 | 部署和开发人员 | — | scripts/install-hooks |
| `scripts/inventory.py` | 生成各模块的清单：uv run python scripts/inventory.py [--check] | 命令 | 部署和开发人员 | — | scripts/inventory.py |
| `scripts/record_extraction_samples.py` | 录“AI 提取背景事实”的评测样例（Q-238）：对 tests/modules/data/extraction/inputs.json 中的虚构文本各调用一次大模型， | 命令 | 部署和开发人员 | — | scripts/record_extraction_samples.py |

### scripts 的配置

| 编号 | 作用 | 形式 | 谁能改 | 谁读 |
|---|---|---|---|---|
| `config/technical.yaml` | 没有业务元素对应的接口、表、列的原因，和本清单中各项的用途 | 文件 | 开发人员，随代码发布 | scripts |
| `config/untestable.yaml` | 基于模型的测试测不到的元素由什么覆盖 | 文件 | 开发人员，随代码发布 | scripts |
| `config/unwritten.yaml` | 声明写入而基于模型的测试没有写到的后置结果由什么覆盖 | 文件 | 开发人员，随代码发布 | scripts |

## semantic

### semantic 的配置

| 编号 | 作用 | 形式 | 谁能改 | 谁读 |
|---|---|---|---|---|
| `EMBED_MODEL` | 检索定义用的向量模型目录；没有配置时按字面检索 | 环境变量 | 部署人员 | semantic |

## student_profile

### student_profile 的入口

| 编号 | 作用 | 形式 | 谁能触发 | 输入 | 位置 |
|---|---|---|---|---|---|
| `archive_impact` | 归档学生前列出准备中的申请，不写入 | GET /students/{id}/archive-impact | 顾问、主管 | id | student_profile.api.mount.archive_impact |
| `archive_student` | 归档学生 | POST /students/{id}/archive | 顾问、主管 | id | student_profile.api.mount.archive_student |
| `correct_background_fact` | 更正背景事实 | POST /background-facts/{id}/corrections | 顾问 | id、content、provenance、score、draft、item | student_profile.api.mount.correct_background_fact |
| `correct_student` | 更正学生信息 | POST /students/{id}/corrections | 顾问 | id、applicant_type、surname_en、given_name_en | student_profile.api.mount.correct_student |
| `create_student` | 建立学生 | POST /students | 顾问 | name、study_status、applicant_type、surname_en、given_name_en、distinction | student_profile.api.mount.create_student |
| `delete_student` | 删除学生 | POST /students/{id}/delete | 主管 | id | student_profile.api.mount.delete_student |
| `deletion_impact` | 删除学生前列出会删除多少资料，不写入 | GET /students/{id}/deletion-impact | 主管 | id | student_profile.api.mount.deletion_impact |
| `discard_fact_extraction` | 丢弃提取的草稿 | POST /fact-extractions/{id}/discard | 顾问 | id、item | student_profile.api.mount.discard_fact_extraction |
| `extract_background_facts` | 提取背景事实 | POST /students/{id}/fact-extractions | 顾问 | id、text、file | student_profile.api.mount.extract_background_facts |
| `fact_extraction` | 背景事实提取的草稿，确认后才由业务活动写入 | GET /fact-extractions/{id} | 顾问、主管 | id | student_profile.api.mount.fact_extraction |
| `pol.apply.daily_archive` | 每日自动归档 | 定时：daily | 系统 | — | tasks.schedule_due |
| `record_background_fact` | 录入背景事实 | POST /students/{id}/background-facts | 顾问 | id、category、content、source、provenance、score_type、score_item、score、test_date、report_issue_date、report_number、test_module、draft、item | student_profile.api.mount.record_background_fact |
| `restore_student` | 恢复学生 | POST /students/{id}/restore | 主管 | id | student_profile.api.mount.restore_student |
| `same_name_students` | 建立学生前列出自己名下的同名学生，包括已归档的 | GET /students/same-name | 顾问 | name | student_profile.api.mount.same_name_students |
| `student_detail` | 学生详情 | GET /students/{id} | 顾问、主管 | id | student_profile.api.mount.student_detail |
| `student_list` | 学生页的列表；对话中按名称查用“学生详情”，按条件查用按条件列出对象的工具 | GET /students | 顾问、主管 | status | student_profile.api.mount.student_list |

### student_profile 的处理

| 编号 | 作用 | 形式 | 由谁引起 | 读 | 写 | 位置 |
|---|---|---|---|---|---|---|
| `act.apply.archive_student` | 归档学生 | 业务活动 | 接口 archive_student | — | student | student_profile.register.archive |
| `act.apply.auto_archive_student` | 自动归档学生 | 业务活动 | 策略 每日自动归档 | — | student | student_profile.register.archive |
| `act.apply.correct_background_fact` | 更正背景事实 | 业务活动 | 接口 correct_background_fact | background_fact | background_fact、background_fact__background_source_text、background_fact_correction | student_profile.register.correct |
| `act.apply.correct_student` | 更正学生信息 | 业务活动 | 接口 correct_student | — | student | student_profile.register.correct_student |
| `act.apply.create_student` | 建立学生 | 业务活动 | 接口 create_student | — | student | student_profile.register.create |
| `act.apply.delete_student` | 删除学生 | 业务活动 | 接口 delete_student | — | — | student_profile.register.delete |
| `act.apply.extract_background_facts` | 提取背景事实 | 业务活动 | 接口 extract_background_facts | background_fact、stored_file | background_source_text | student_profile.extract.handler.extract |
| `act.apply.record_background_fact` | 录入背景事实 | 业务活动 | 接口 record_background_fact | background_fact | background_fact、background_fact__background_source_text | student_profile.register.record |
| `act.apply.restore_student` | 恢复学生 | 业务活动 | 接口 restore_student | — | student | student_profile.register.restore |
| `archive_impact` | 归档前列出：准备中（含待递交）的申请 | 查询 | 接口 archive_impact | — | — | student_profile.queries.register.archive_impact |
| `deletion_impact` | 删除学生前列出会删除多少资料，不写入 | 查询 | 接口 deletion_impact | application、background_fact、background_source_text、ps_document、ps_version | — | student_profile.queries.register.impact |
| `ext.apply.ai_extract_background_facts` | AI 提取背景事实 | 扩展点 | 提取背景事实 | — | — | student_profile.extract.ai_provider.run |
| `ext.apply.transcript_template` | 成绩单模板解析 | 扩展点 | 提取背景事实 | stored_file | — | student_profile.extract.template_provider.run |
| `fact_draft_items` | 工作台：提取出来还没处理完的背景事实草稿（草稿不过期，一直列着） | 查询 | 工作台：student_profile | student | — | student_profile.queries.register.items |
| `fact_extraction` | 背景事实提取的草稿，确认后才由业务活动写入 | 查询 | 接口 fact_extraction | — | — | student_profile.queries.register.extraction |
| `same_name_students` | 自己名下的同名学生，包括已归档的：姓名加区分说明必须唯一，建立前要知道 | 查询 | 接口 same_name_students | student | — | student_profile.queries.register.namesakes |
| `student_detail` | 学生详情 | 查询 | 接口 student_detail | app_user、background_fact、background_fact__background_source_text、background_fact_correction、background_source_text、student | — | student_profile.queries.register.detail |
| `student_list` | 缺省为服务中的；status 为 archived 时只取已归档的，须有查看它们的权限 | 查询 | 接口 student_list | app_user、application、student | — | student_profile.queries.register.students |

### student_profile 的数据

| 编号 | 作用 | 形式 | 谁写 | 谁读 |
|---|---|---|---|---|
| `background_fact` | 背景事实 | 表 | student_profile | application |
| `background_fact__background_source_text` | 背景事实与依据材料多对多，用中间表存 | 表 | student_profile | — |
| `background_fact_correction` | 更正记录 | 表 | student_profile | — |
| `background_source_text` | 背景原文 | 表 | student_profile | — |
| `student` | 学生 | 表 | student_profile | application |

## tasks

### tasks 的入口

| 编号 | 作用 | 形式 | 谁能触发 | 输入 | 位置 |
|---|---|---|---|---|---|
| `expire_tasks` | 删除结束满保存期的任务的参数和结果，只留编号 | 定时：每天 | 系统 | — | tasks.expirer.run |

### tasks 的处理

| 编号 | 作用 | 形式 | 由谁引起 | 读 | 写 | 位置 |
|---|---|---|---|---|---|---|
| `expire_tasks` | 删除结束满保存期的任务的参数和结果，只留编号 | 后台任务 | 每天 | — | task | tasks.expirer.run |

### tasks 的数据

| 编号 | 作用 | 形式 | 谁写 | 谁读 |
|---|---|---|---|---|
| `task` | 后台任务 | 表 | tasks | files、program_knowledge、student_profile、web |

## version

### version 的配置

| 编号 | 作用 | 形式 | 谁能改 | 谁读 |
|---|---|---|---|---|
| `APP_VERSION` | 程序版本，记入每次运行；没有配置时取 Git 提交 | 环境变量 | 部署人员 | version |

## web

### web 的入口

| 编号 | 作用 | 形式 | 谁能触发 | 输入 | 位置 |
|---|---|---|---|---|---|
| `forget_receipts` | 删除过期的幂等键和回执 | 定时：每天 | 系统 | — | web.forget_receipts.run |
| `health` | 服务能否访问数据库，发布时和容器判断用 | GET /health | 所有人 | — | web.app.build.health |
| `me` | 当前登录者，页面显示用 | GET /me | 所有人 | — | web.app.build.me |
| `projection_labels` | 页面显示的业务名称和取值名称 | GET /projection/labels | 所有人 | — | web.app.build.labels |
| `session_login` | 登录 | POST /session | 所有人 | login、password | web.app.build.session_login |
| `session_logout` | 退出登录 | DELETE /session | 所有人 | — | web.app.build.session_logout |
| `task_pasted_text` | 官网页面取不到时粘贴页面内容，继续同一任务 | POST /tasks/{task_id}/pasted-text | 顾问 | task_id、text | web.app.build.task_pasted_text |
| `task_retry` | 重试失败的后台任务 | POST /tasks/{task_id}/retry | 顾问 | task_id | web.app.build.task_retry |
| `task_status` | 后台任务的进度 | GET /tasks/{task_id} | 顾问 | task_id | web.app.build.task_status |
| `workbench_items` | 工作台待办 | GET /workbench-items | 顾问 | — | web.app.build.workbench |

### web 的处理

| 编号 | 作用 | 形式 | 由谁引起 | 读 | 写 | 位置 |
|---|---|---|---|---|---|---|
| `forget_receipts` | 删除过期的幂等键和回执 | 后台任务 | 每天 | — | idempotency_key | web.forget_receipts.run |
| `task_status` | 后台任务的进度 | 查询 | 接口 task_status | task | — | web.app.build.status_of |

### web 的数据

| 编号 | 作用 | 形式 | 谁写 | 谁读 |
|---|---|---|---|---|
| `idempotency_key` | 命令接口的幂等键，重复提交时返回原来的回执 | 表 | web | — |

### web 的配置

| 编号 | 作用 | 形式 | 谁能改 | 谁读 |
|---|---|---|---|---|
| `APP_COOKIE_SECURE` | 为 1 时会话 Cookie 只经 HTTPS 发送 | 环境变量 | 部署人员 | web |
| `APP_ORIGINS` | 允许提交写请求的页面来源 | 环境变量 | 部署人员 | web |

## worker

### worker 的入口

| 编号 | 作用 | 形式 | 谁能触发 | 输入 | 位置 |
|---|---|---|---|---|---|
| `server/worker.py` | 后台任务进程（模块设计 tasks.md） | 命令 | 部署和开发人员 | — | server/worker.py |

### worker 的配置

| 编号 | 作用 | 形式 | 谁能改 | 谁读 |
|---|---|---|---|---|
| `TASK_MINUTES` | 一个后台任务的时限 | 环境变量 | 部署人员 | worker |
| `WORKER_THREADS` | 后台任务的执行线程数 | 环境变量 | 部署人员 | worker |
