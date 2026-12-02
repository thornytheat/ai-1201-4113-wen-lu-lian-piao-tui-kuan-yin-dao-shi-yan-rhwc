# 文旅联票退款引导实验业务模块和回归

- 领域为 AI/ML - 搜索与推荐。
- 文旅联票售后运营由联票退款入口引导曝光生成受保障频道保护的退款导流决策。
- 状态路径为 联票入口配置 → 售后人群保护 → 互斥实验 → 分流、曝光与熔断。

## 功能模块

| 模块 | 工作内容 | 入口 | 核心文件 | 测试 |
| --- | --- | --- | --- | --- |
| M1 退款入口发布簿 | 退款入口发布簿 | `/api/refunds/entry` | `src/pass_refunds/refund_rollouts/contracts.py` `src/pass_refunds/refund_rollouts/index_storage.py` `src/pass_refunds/refund_rollouts/service.py` | `tests/test_refund_rollouts.py` |
| M2 联票用语 | 联票用语 | `/api/refunds/entry` | `src/pass_refunds/pass_terminology/contracts.py` `src/pass_refunds/pass_terminology/formulation.py` `src/pass_refunds/pass_terminology/service.py` | `tests/test_pass_terminology.py` |
| M3 旅程匹配召回 | 旅程匹配召回 | `/api/refunds/entry` | `src/pass_refunds/journey_recall_ticket/contracts.py` `src/pass_refunds/journey_recall_ticket/matching.py` `src/pass_refunds/journey_recall_ticket/service.py` | `tests/test_journey_recall_ticket.py` |
| M4 售后适用人群 | 售后适用人群 | `/api/refunds/entry` | `src/pass_refunds/refund_eligibility/contracts.py` `src/pass_refunds/refund_eligibility/conditions.py` `src/pass_refunds/refund_eligibility/service.py` | `tests/test_refund_eligibility.py` |
| M5 联票入口实验 | 联票入口实验 | `/api/refunds/entry` | `src/pass_refunds/refund_exposure/contracts.py` `src/pass_refunds/refund_exposure/observations.py` `src/pass_refunds/refund_exposure/service.py` | `tests/test_refund_exposure.py` |
| M6 导流路径 | 导流路径 | `/api/refunds/entry` | `src/pass_refunds/refund_path_choice/contracts.py` `src/pass_refunds/refund_path_choice/selection.py` `src/pass_refunds/refund_path_choice/service.py` | `tests/test_refund_path_choice.py` |
| M7 退款分流决定 | 退款分流决定 | `/api/refunds/entry` | `src/pass_refunds/refund_guidance/contracts.py` `src/pass_refunds/refund_guidance/receipt.py` `src/pass_refunds/refund_guidance/service.py` | `tests/test_refund_guidance.py` |

## 边界条件与证据

| 类型 | 触发 | 影响 | 处理 | 处理位置 | 测试 |
| --- | --- | --- | --- | --- | --- |
| TRAP-54 | 发布版本与倒排错配 | 变更后历史版误用新倒排 | 按历史版本读取索引并验证回滚 | `src/pass_refunds/refund_rollouts/index_storage.py` | `tests/test_refund_rollouts.py::TestReleaseLedger::test_release_restores_previous_postings` |
| TRAP-45 | Unicode 展开偏移 | 用归一化字符位置切原文 | 保留原始字符区间 | `src/pass_refunds/pass_terminology/formulation.py` | `tests/test_pass_terminology.py::TestQueryIntake::test_offsets_point_back_to_original_input` |
| TRAP-53 | 批次内输入顺序变化 | 同一个检索被同批其他记录影响 | 按独立查询评分并确定性打破并列 | `src/pass_refunds/journey_recall_ticket/matching.py` | `tests/test_journey_recall_ticket.py::TestRetrieval::test_permuting_visible_records_keeps_same_order` |
| TRAP-44 | 异常行污染候选 | 无效时钟越过资格筛选 | 逐条掩码和记录原因 | `src/pass_refunds/refund_eligibility/conditions.py` | `tests/test_refund_eligibility.py::TestEligibility::test_malformed_dates_are_masked_independently` |
| TRAP-42 | 观察数据发生在请求以后 | 未来记录抬高线上值 | 观测和接收时间同时对齐 | `src/pass_refunds/refund_exposure/observations.py` | `tests/test_refund_exposure.py::TestOperationalSignals::test_invalid_source_clock_is_excluded` |
| TRAP-32 | 无效排序数值 | NaN 破坏顺序和 JSON | 在排序前拦截非有限值 | `src/pass_refunds/refund_path_choice/selection.py` | `tests/test_refund_path_choice.py::TestLiveSelection::test_irrelevant_numeric_outlier_does_not_propagate` |
| TRAP-19 | 异常发布中的业务前置条件 | 按正常流程继续下发项目 | 输出领域兜底或对应经核验的备用估算 | `src/pass_refunds/refund_guidance/receipt.py` | `tests/test_refund_guidance.py::TestIssuedResult::test_malformed_input_yields_an_auditable_fallback` |
