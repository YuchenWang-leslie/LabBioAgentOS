# 按需复用和局部修订 Skill

这些 Python 接口由调用者显式启用。它们接收已经获准使用的记录，返回局部视图、审查决定或候选程序。默认工作流、Gold Skill 的审批流程和已存版本保持不变。

## 选取可复核的原文

用 [Procedure 和 Excerpt](../src/labbioagentos/skills/procedure_memory.py) 绑定记录标识、上下文和原文。Agent 提议行号范围，行号从 1 开始，两端均包含。[fit_ranked_spans](../src/labbioagentos/skills/procedure_budget.py) 按优先级保留整段，再按原文顺序返回。首选段超出预算会报错。显式空选择表示放弃引用。

```python
from labbioagentos.skills.procedure_budget import fit_ranked_spans
from labbioagentos.skills.procedure_memory import Excerpt, Procedure

source = Procedure("example", "unit conversion", "def convert(x):\n    return x / 100\n")
spans = fit_ranked_spans(((1, 2),), line_count=len(source.lines()), line_budget=2)
view = Excerpt(source.fingerprint, spans).project(source, line_budget=2)
assert view["extracts"] == [source.text.rstrip()]
```

在检索和投影之间保存选取时的指纹。记录内容或上下文改变后，旧指纹应当失效。调用者仍需检查身份、访问权限和允许发送的内容。

## 选择历史信息

[consult.respond](../src/labbioagentos/skills/portable/consult.py) 接收公开接口、新请求、已核验的源文本、回调和角色配置。回调签名为 `call(role, packet, settings)`。各角色只拿到当前步骤的输入。

| 角色 | 需要返回的内容 | 历史信息如何流动 |
| --- | --- | --- |
| `ask` | `decisions` 中每项有 `question` 和 `source` | 按当前请求给每个问题标记 `PRIOR` 或 `CURRENT` |
| `answer` | `value` 和 `lines` | 只查询标为 `PRIOR` 的问题，每次读取一个问题和获准展示的带行号原文 |
| `implement` | `program` | 接收当前请求和筛选后的回答，启用 `cite_lines=True` 后可附有效引文 |

未提议继承时会跳过查阅。查阅失败会返回 `invalid_lookup`。生成的程序状态为 `unverified_source`，需要另行验证。源文本本身也须经过授权和限长，行号不能代替授权。

## 局部改写与复核

[skill_update](../src/labbioagentos/skills/portable/skill_update.py) 通过调用者提供的 `send(role, packet, config, model)` 请求模型。调用者负责核实服务端真实响应、限制上下文和输出长度，返回 `requested_model`、`effective_model`、`returned_models` 与 `answer`。本项目评测的请求、有效配置和服务返回均应为 `mimo-v2.6-flash`。

1. `design` 让模型声明入口、函数签名和职责。`bind` 要求独立验证回调确认组装版本与原程序一致。
2. `propose` 默认先规划，再只向实现角色发送被选函数的契约与要求。空计划保留原函数。`mode="single"` 允许同一次调用完成选择和编写。
3. `install` 在内存中组装候选文本，核对签名和改动集合，并检查未改函数的内容。它不会执行所生成的源码，也不会写入技能库。
4. [retain](../src/labbioagentos/skills/portable/retain.py) 用替换检查确认旧选择能否继续产生可区分的结果。[recovery](../src/labbioagentos/skills/portable/recovery.py) 还会恢复旧设置并比对原始输出。[catalog](../src/labbioagentos/skills/portable/catalog.py) 查找能够复现候选输出的唯一最小组合。

验证器应在隔离环境中执行独立检查。语法检查不提供执行隔离。测量回调接收程序文本，返回按视图组织的 `mapped` 数量和 `scores` 字典。有限输入上的匹配无法证明程序普遍等价，也不能代替对当前请求的审阅。完整的离线调用示例见 [test_portable_skill.py](../tests/test_portable_skill.py)。

## 配对比较与经验审查

- [ComparisonRequest](../src/labbioagentos/skills/comparison_request.py) 分开呈现目标、可比性和方向。配对数据留在本地，按明确指定的标识对齐。没有形成有效一致意见时返回错误，不能把它计为有依据的暂缓判断。
- [AdviceReview](../src/labbioagentos/skills/experience_review.py) 将一次决定绑定到原陈述及引用证据。调用者显式提供 [ReviewPolicy](../src/labbioagentos/skills/review_policy.py)。支持的新建议可提议学习，支持的历史建议可复用，证据未决或冲突时可暂缓或驳回。
- [prediction_vote](../src/labbioagentos/skills/prediction_vote.py) 按完整预测和引用表决，缺失项保留在分母里。[PairedFeedback](../src/labbioagentos/skills/reuse_evidence.py) 分开统计引入建议后新增和丢失的正确判断。

## 运行离线测试

在已安装测试依赖的仓库根目录运行以下命令。新增用例使用合成输入和本地回调，无需模型密钥。

```bash
python -m pytest -q tests/test_procedure_memory.py tests/test_procedure_budget.py \
  tests/test_comparison_context.py tests/test_comparison_request.py \
  tests/test_comparison_reuse.py tests/test_skill_paired.py tests/test_order_relation.py \
  tests/test_reuse_evidence.py tests/test_experience_review.py \
  tests/test_prediction_vote.py tests/test_portable_skill.py
```

正式保存、审批和启用仍遵循 [Gold Skill 操作说明](GOLD_SKILL_OPERATIONS.md)。
