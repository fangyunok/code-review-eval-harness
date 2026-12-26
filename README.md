# Code Review Eval Harness · AI 代码评审评测

[![test](https://github.com/fangyunok/code-review-eval-harness/actions/workflows/test.yml/badge.svg)](https://github.com/fangyunok/code-review-eval-harness/actions/workflows/test.yml)
[![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

用同一批代码变更，比较多个 AI 评审工具**发现了哪些缺陷、漏掉了什么、误报了多少**。评测分两步，先检查返回的 JSON 能否解析，再把每条意见与已标注的缺陷逐一匹配。报告单独列出被漏掉的严重缺陷。

[5 份评审样本](data/samples.jsonl) · [离线演示](demo.py) · [示例看板文件](examples/dashboard.html) · [缺陷匹配算法](src/code_review_eval/aligner.py)

## 从一处漏报看两组结果

[第 5 条样本](data/samples.jsonl#L5) 在同一行标注了两个问题。`model-a` 发现文件未关闭，却漏掉异常处理。`model-b` 两个都报了，还给出一条标注之外的意见，计为误报。

| 预设响应 | 命中 | 漏报 | 误报 | Precision | Recall | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `model-a` | 3 | 3 | 0 | 1.0000 | 0.5000 | 0.6667 |
| `model-b` | 6 | 0 | 1 | 0.8571 | 1.0000 | 0.9231 |

表中汇总了 5 份代码变更、6 处标注缺陷。[演示脚本](demo.py) 使用两组固定响应，便于核对计算过程。这些分数仅用于演示，不能代表线上模型的效果。

## 离线运行

Python 3.10+ 即可运行演示，无需安装第三方依赖或配置密钥。

```bash
git clone https://github.com/fangyunok/code-review-eval-harness.git
cd code-review-eval-harness
python demo.py
```

命令打印对照表，并写出 `reports/report.md` 和 `reports/report.json`。要看交互图表，在本地用浏览器打开 `examples/dashboard.html`。示例文件内嵌了数据和 ECharts，GitHub 页面显示的是源码。

### 用命令行验证质量门禁

安装 CLI 和开发依赖，使用已有的 5 条样本运行异步评测。

```bash
python -m pip install -e ".[dev]"
python -m pytest -q
creh eval --benchmark data/samples.jsonl --synthetic 0 --dashboard dashboard.html
```

- [CLI](src/code_review_eval/cli.py) 默认复用已有评测集。目标文件不存在且未指定数据源时，默认生成 200 条合成样本。传入 `--synthetic 0` 并省略 `--repo` 可要求只读已有数据。传入正数或指定 `--repo` 会重建目标文件。
- **上面的 `creh eval` 预期退出码为 1。** 未指定 `--model` 时，[异步模拟后端](src/code_review_eval/async_eval.py) 每次都返回空意见。即使格式合规，所有标注缺陷也都会漏报，F1 为 0，低于默认阈值 0.5。两组模拟响应的对照实验请运行 `python demo.py`。
- [运行记录](src/code_review_eval/runstore.py)保存在 `runs/<run_id>/run.json` 和 `report.md`。打开 `dashboard.html` 可检查跨模型指标、各类漏报、严重缺陷明细，以及多次运行后的 F1 趋势。

## 评分方法

| 层次 | 检查内容 | 查看实现 |
| --- | --- | --- |
| Harness | 能否解析 JSON，`issues` 列表中的类型、严重度和描述是否合规 | [提示词和解析器](src/code_review_eval/harness.py) |
| Model | 每条预测能否匹配标注缺陷，汇总精确率、召回率和 F1 | [对齐算法](src/code_review_eval/aligner.py) · [归因报告](src/code_review_eval/report.py) |

[异步评测](src/code_review_eval/evaluate.py)会把调用失败的样本按空意见计分。因此召回率下降时，建议先看 `failed`、`parse_rate` 和 `format_ok_rate`，再查漏报清单。

1. **检查类型。** 类型不同直接排除。严重度用于列出 `critical` 漏报，默认不参与匹配打分。
2. **计算相似度。** [位置得分](src/code_review_eval/location.py)依据文件名和行距，默认行距容忍参数为 3。[文本得分](src/code_review_eval/semantic.py)默认使用词集合的 Jaccard 相似度，也可在 Python 中向 `ModelEvaluator` 注入语义匹配器。
3. **一对一匹配。** 位置和文本各占 50%。按预测顺序选择尚未匹配且得分最高的标注，达到 0.5 即命中。未匹配的预测计为误报，剩余标注计为漏报。

同一位置有多个同类型缺陷时，默认位置分本身就可能达到阈值。若需严格区分同一行的两条意见，可调整 `match_threshold` 并结合[对齐测试](tests/test_aligner.py)复核。

## 使用自己的评测集

[构建脚本](src/code_review_eval/datasets/pipeline.py)支持合成样本与 GitHub PR，也可混合构建。以下命令分别写入独立文件。

```bash
# 合成样本，指定随机种子
python -m code_review_eval.datasets.pipeline --output data/benchmark.jsonl --synthetic 200 --seed 42

# 仅从公开 PR 抽取，需联网
python -m code_review_eval.datasets.pipeline --output data/benchmark-pr.jsonl --synthetic 0 --repo psf/requests,pandas-dev/pandas

# 混合构建
python -m code_review_eval.datasets.pipeline --output data/benchmark-mixed.jsonl --synthetic 200 --repo psf/requests
```

[数据校验](src/code_review_eval/datasets/validation.py)会检查字段、标注并按 diff 去重。以第一条命令为例，`data/benchmark.manifest.json` 记录实际保留的样本数、来源、种子、时间和内容摘要。复现对比时请同时保留该文件和 JSONL。

[PR 抽取器](src/code_review_eval/datasets/github_source.py)把评审评论映射为缺陷描述和代码位置，根据关键词推断类型及严重度。检查构建输出中的 `real_collected`、`real_errors` 和 `passed`，再抽查标注质量。公开 PR 可能没有可用评论，也可能包含建议性意见。可选的 `--token-file` 指定本机凭据文件，勿将密钥提交到仓库。

### 样本格式

每行存一个 JSON 对象。下面将[第 2 条样本](data/samples.jsonl#L2)展开以便阅读。

```json
{
  "id": "sample-002",
  "title": "除零未防护",
  "repo": "billing-service",
  "context": "计算客单价，分母 divisor 可能为 0。",
  "diff": "def average(total, count):\n-    return total / count if count else 0\n+    return total / count",
  "defects": [
    {
      "id": "d002-1",
      "type": "logic",
      "severity": "critical",
      "message": "count 为 0 时发生除零错误，未做防护",
      "location": "billing.py:18"
    }
  ]
}
```

[字段定义](src/code_review_eval/schema.py)支持 `logic`、`security`、`performance`、`style` 四类缺陷，以及 `critical`、`major`、`minor` 三档严重度。使用自建数据时，请为样本分配唯一 ID，在 diff 或上下文中提供可用于定位的文件名和行号。

## 连接真实模型

`creh eval --model` 走 [`OpenAIAsyncBackend`](src/code_review_eval/backends.py)。以下 Bash 示例假设已经在环境中设置 `OPENAI_API_KEY`、`MODEL_NAME`、`BASE_URL`，并且模型和地址属于同一服务。调用会把 diff 和上下文发送到所选端点，可能产生费用。

```bash
python -m pip install -e ".[openai]"
creh eval --benchmark data/samples.jsonl --synthetic 0 \
  --model "$MODEL_NAME" --base-url "$BASE_URL" \
  --thresholds '{"f1": 0.5, "recall": 0.6}' \
  --dashboard dashboard.html
```

同一端点支持多个模型时，可用逗号分隔模型名。`--concurrency`、`--timeout` 和 `--retries` 分别配置并发数、单次超时和最多尝试次数，默认值为 8、60 秒、3 次。可用 `--min-interval` 调整调用间隔。

### Python 接口

| 后端 | 调用方式 | 依赖 |
| --- | --- | --- |
| `OpenAIAsyncBackend` / `OpenAICompatibleBackend` | OpenAI 兼容接口，异步 / 同步 | `.[openai]` |
| `AnthropicAsyncBackend` | Anthropic Messages，异步 | `.[anthropic]` |
| `OllamaAsyncBackend` | 本地 Ollama HTTP，异步 | Python 标准库 |

下面用预设响应生成与开头相同的双模型看板。安装项目后在仓库根目录运行，可将后端替换为上表中的异步实现。

```python
from code_review_eval import (
    QualityGate, RunStore, evaluate_async, extract_from_report, load_samples, write_dashboard,
)
from code_review_eval.async_eval import FakeAsyncBackend
from demo import MODEL_A_RESPONSES, MODEL_B_RESPONSES

result = evaluate_async(
    samples=load_samples("data/samples.jsonl"),
    async_backends={
        "model-a": FakeAsyncBackend(MODEL_A_RESPONSES),
        "model-b": FakeAsyncBackend(MODEL_B_RESPONSES),
    },
    max_concurrency=1,  # 按样本顺序取用固定响应
    run_store=RunStore(),
    gate=QualityGate({"f1": 0.7, "recall": 0.6}),
)
write_dashboard(extract_from_report(result["report"]), "comparison.html")
print(result["gate_result"].to_dict())
```

[质量门禁](src/code_review_eval/gate.py)逐个检查模型。F1、Precision、Recall、`parse_rate` 和 `format_ok_rate` 设置下限，严重漏报数 `missed_critical_count`、误报数 `false_positive_count` 和调用失败数 `failed` 设置上限。指定的指标缺失时检查失败。例如 `{"parse_rate": 0.99, "missed_critical_count": 0}` 要求解析率至少 99%，且不能漏掉严重缺陷。

示例中 `model-a` 的 F1 和 Recall 都低于要求，整体检查失败。接入 CI 时可在脚本末尾加入 `raise SystemExit(result["gate_result"].exit_code)`，通过返回 0，未通过返回 1。

## 开发与后续计划

- [测试](tests/)覆盖对齐、数据构建、模型后端、并发执行及看板。[`make check`](Makefile) 依次运行 pytest、Ruff 和 mypy。[GitHub Actions](.github/workflows/test.yml) 配置了 Python 3.10、3.11、3.12 矩阵，并执行评测集构建和离线演示。
- 后续计划包括细化同一位置的多缺陷匹配、按产品线拆分漏报统计、扩充标注类型。
