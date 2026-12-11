# PetMind 私邀试用 MVP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在dev把已确认的单次面部疼痛辅助评估交付为受邀手机用户可试用、可核查费用和数据生命周期的版本。

**Architecture:** 沿用FastAPI、SQLAlchemy、Worker和现有前端，不重建主应用。结果标记独立计算；试用访问、额度、费用和保留控制分别置于独立模块，以数据库事务与原有lease约束串联。研究页不替代主应用。

**Tech Stack:** Python、FastAPI、Pydantic、SQLAlchemy、Alembic、现有多模态适配器、JavaScript及Node测试。

**Spec:** `docs/superpowers/specs/2026-11-01-petmind-private-pilot-design.md`（已确认v1.0）。

## Global Constraints

- 仅dev开发，先保留当前混合暂存/未暂存与未跟踪工作，不能覆盖或盲目全部提交。
- 10人、14天、每人20次、总计200次、人民币预算100元；用户免费。
- 2分钟提交总时限；用户主动重试；技术失败退用户次数但不抹去服务商费用。
- 10分钟同账户/猫/图/模型/规则结果复用；明确重新分析可绕过复用但不能绕过额度。
- 原图及训练照片副本首次上传后30天到期；文字记录保留至试用结束后90天。
- 默认训练明确告知且可关闭；模型标注不能直接充当人工真值；不自动重训或发布。
- 无法核实预算就暂停新评估；不将估计账本伪称服务商精确账单。
- 模型/数据库/密钥/试用用户资料不提交Git。

## Review Focus

- 同账户并发提交最后一次额度，及跨账户复用/导出，必须避免超扣和泄漏（Task2、4）。
- 上游超时可能已收费，退款用户次数不能同时无条件释放项目预算（Task3）。
- 排队到期与迟到响应竞态，必须同时服从120秒deadline和租约（Task4）。
- 已复制、已撤回、删除失败及dead_letter样本不能继续训练或虚报已清理（Task5）。
- 拒判、技术失败、缓存命中和重复回调不能污染试用失败率或重复计数（Task6）。

## 文件边界

保留 `models.py`、`schemas.py`、`api.py` 作为现有持久化与接口入口。新增 `pilot_access.py` 管访问与邀请，`pilot_quota.py` 管调用次数，`pilot_budget.py` 管费用预留及结算，`retention.py` 管保留/训练副本。每项用独立Alembic迁移与测试，按现有0005后顺序编号。`observation.py`只管观察解释，不混入预算逻辑。

### Task1：结果标记与可理解反馈

**Files:** 修改 `backend/petmind/observation.py`、`app.js`、`backend/petmind/schemas.py`；新增 `backend/tests/test_observation_markers.py`、`tests/observation-markers.test.js`。

**Interfaces:** `ObservationContent.reference_summary` 新增稳定的 `marker_code`、`marker_text`、`marker_version`，沿用total/max_score/scorable_count；UI只渲染服务器标记，不自行推导临床等级。

- [ ] 先写失败测试：3项含2分仍information_insufficient；4项全0；4项含1无2；4项含2；5项各边界；证据/标记文本转义；旧历史可读。
- [ ] 运行新测试确认失败，按冻结方案表格实现，记录规则版本；不擅自修改原有就医提示规则。
- [ ] 页面显示有效分母、缺项及模型参考，添加“能否理解标记及依据”的自愿反馈字段。
- [ ] Python/Node新测试通过，再验原有观察/导出测试；只提交本任务明确归属改动。

### Task2：私邀账户与累计调用额度

**Files:** 新增 `backend/petmind/pilot_access.py`、`backend/petmind/pilot_quota.py`、`backend/migrations/versions/0006_private_pilot.py`、`backend/tests/test_pilot_access.py`、`backend/tests/test_pilot_quota.py`；修改 `models.py`、`schemas.py`、`api.py`、`services.py`、`config.py`、`api-client.js`、`app.js`。

**Interfaces:** `assert_pilot_access(db,user,now)->None`；`reserve_quota(db,user,analysis_id,now)->QuotaReservation`；`settle_quota(db,analysis_id,outcome)->None`。outcome为valid_result/valid_unscorable/technical_failure；API提供试用状态与余额，不公开他人资料。

- [ ] 先测试：无邀请不允许新评估；10席上限；每人20次及总200次；同一幂等请求只预留一次；两个并发请求争最后一席额度。
- [ ] 运行失败后实现邀请码/账户绑定、统一试用窗口、事务预留与幂等结算；额度限制与每分钟限速分开。
- [ ] 测试截止/耗尽只阻止新评估，不阻止所属历史/导出/删除；技术失败退次数，合理拒判扣一次，重复结算无效。
- [ ] 迁移在隔离SQLite及拟部署PostgreSQL环境验证；提交明确归属改动。

### Task3：可核查费用与保守预算暂停

**Files:** 新增 `backend/petmind/pilot_budget.py`、`backend/migrations/versions/0007_pilot_cost_ledger.py`、`backend/tests/test_pilot_budget.py`；修改 `models.py`、`ai/multimodal.py`、`multimodal_worker.py`、`config.py`。

**Interfaces:** `reserve_budget(db,analysis_id,ceiling_cny,pricing_version)->BudgetReservation`；`record_attempt(db,analysis_id,attempt_id,usage,status)->None`；`reconcile_budget(db,reservation_id,actual_cny,evidence)->None`。金额用Decimal/定点，禁止浮点账本。

- [ ] 先核实所用模型官方计量、价格及服务商限额能力，记录来源与价格版本；没有可信上界或费用依据时保持暂停，不触发真实审查/模型请求来猜价格。
- [ ] 先测试：并发超100元预留被拒；费用未知不放行；成功用量结算；超时费用未知继续占保守预留；重复usage回调不重复计费。
- [ ] 失败测试后实现尝试级usage与费用账本、预算预留/人工核对入口、暂停原因；用户次数退回与项目成本独立。
- [ ] 验证费用/配置不会通过普通用户接口泄露；以隔离账本测试通过后提交。

### Task4：总时限、手动重试与重复图复用

**Files:** 修改 `services.py`、`worker.py`、`multimodal_worker.py`、`api-client.js`、`app.js`；新增 `backend/tests/test_pilot_jobs.py`、`tests/pilot-jobs.test.js`；必要迁移 `0008_pilot_job_deadlines.py`。

**Interfaces:** 提交时持久化 `deadline_at=created_at+120秒`；`find_reusable_result(db,user,cat,image_sha,model_version,marker_version,now)->Analysis|None`；消费Task2/3预留和结算接口。API显式区分复用、重新分析和新任务。

- [ ] 先测试：120秒边界、排队过期不发请求、处理过期迟到不得覆盖、同账户同猫同图10分钟复用、不同账户/猫/版本不复用。
- [ ] 确认失败后实现前后端统一deadline、停止自动模型重试；复制结果明确保留原请求与时间，不假称新调用。
- [ ] 用户明确重新分析才发新请求；重试有速率保护。离开页面不等于取消任务，历史可续查；复用不再次扣额度。
- [ ] 验旧租约、授权及跨账户导出回归；提交明确归属改动。

### Task5：训练用途与原图/副本/记录保留

**Files:** 新增 `backend/petmind/retention.py`、`backend/migrations/versions/0009_media_retention.py`、`backend/tests/test_retention.py`；修改 `models.py`、`schemas.py`、`api.py`、`cleanup.py`、`api-client.js`、`app.js`。

**Interfaces:** `schedule_retention(db,media,first_uploaded_at)->None`；`expire_due_media(db,now)->RetentionRun`；`withdraw_training(db,user,now)->None`。训练样本关联source_media_id、用途版本、授权记录、同一expires_at及训练批次记录。

- [ ] 先测试：新上传默认训练且明确可关闭；旧照片不追溯授权；关闭训练仍可分析；模型预标注与人工真值来源隔离。
- [ ] 测试上传30天边界、复制不延长、原图和所有副本进入实际清理、撤回停止后续训练、清理失败重试及dead_letter不可训练。
- [ ] 确认失败后实现用途/样本池/过期扫描，复用持久清理队列；记录试用结束后90天清理，原图过期但记录未过期时显示准确状态。
- [ ] 验用户提前删除、归属校验、同一对象重复清理、已训练批次追溯；不实现精确模型遗忘承诺。隔离存储验收后提交。

### Task6：手机试用、监测与发布验收

**Files:** 新增 `backend/petmind/pilot_metrics.py`、`backend/tests/test_pilot_metrics.py`、`docs/pilot-runbook.md`；修改 `api.py`、`config.py`、部署配置及前端反馈页。

**Interfaces:** 只允许负责人访问 `pilot_report` 和试用暂停/恢复操作。统计独立受邀用户完成流程与理解反馈人数、技术失败、合理拒判、复用、预算和清理状态。

- [ ] 先测试：技术失败率的统计分母与独立用户计数固定；缓存/重复回调不重复记真实调用；失败和合理拒判分开；无权限不能读取或恢复试用。
- [ ] 实现运行报表与明确暂停状态，邀请名单/起止时间/负责人/费用依据缺失时不开放。使用HTTPS和受邀账户，从真实手机完成上传、等待、拒判、额度耗尽、历史、导出和删除。
- [ ] 核实JSON文件实际落盘，不能只凭下载按钮点击宣称完成。用真实服务进行受控超时/失败验收，记录预算和用户余额变化。
- [ ] 按冻结方案8名完成、8名理解、技术失败率≤10%、无泄漏串图伪造、控制项可核查的门槛做试用复盘；未达标保持小范围或暂停，不宣称临床验证。
- [ ] 最终完整回归与独立代码审查，修复Critical/Important后整理可审阅提交；发布前核对实际域名、费用控制和每日负责人。

## 验证命令与环境

主应用：仓库根目录 `backend/.venv-vision/bin/python -m pytest -q backend/tests`；前端 `node --test tests/*.test.js`；差异 `git diff HEAD --check`。测试使用隔离数据库与媒体目录，不对真实用户数据drop_all。

研究代码另用已安装requirements-lock.txt的研究环境运行 `python -m pytest -q tests`。原研究环境的历史结果为52项及5子测试通过、3项因训练产物缺失跳过，不冒充本方案已实现。

## 自查结果

冻结方案各节对应Task1–6；Review Focus各风险已落到任务测试。所有新任务保持未勾选。技术默认值及存储实现可由执行者在不改变已确认产品规则的前提下细化；改变预算、期限、标记或验收门槛需显式记录需求变更。

## 接口类型与统计口径补充

- QuotaReservation在pilot_quota.py定义，字段reservation_id、analysis_id、user_id、state（held/consumed/released）。合法的不足4项观察属于valid_unscorable。
- BudgetReservation在pilot_budget.py定义，字段reservation_id、analysis_id、ceiling_cny（Decimal）、pricing_version、state（held/reconciled）。
- RetentionRun在retention.py定义，字段scheduled、deleted、failed、dead_letter计数。
- 技术失败率按任务统计：已接受且最终技术失败的任务数，除以已接受且已终结的非缓存任务数。排队超时算技术失败；未接收请求、缓存、幂等重放不进分母。合理拒判单独计数。
- 完成与理解反馈的人数按不同受邀账户去重。Task6测试须固定以上口径，防止以重试或缓存美化结果。
- 已关闭训练用途的用户，其后续上传继续遵循关闭选择；默认训练不覆盖明确的拒绝选择。
