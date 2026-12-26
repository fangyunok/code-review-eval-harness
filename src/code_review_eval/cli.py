"""工业级评测 CLI：一键构建评测集 + 异步评测 + 质量门禁。

用法：
    python -m code_review_eval.cli eval \
        --benchmark data/benchmark.jsonl \
        --thresholds '{"f1": 0.5}' \
        [--synthetic 200] [--repo owner/repo]

退出码：通过=0，未通过=1，可直接接 CI 当质量否决项。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .async_eval import FakeAsyncBackend
from .evaluate import evaluate_async, load_samples
from .gate import QualityGate
from .runstore import RunStore


def _build_backends_from_responses(responses: dict[str, list[str]]):
    """从预置响应构建异步后端（离线演示用）。"""
    return {name: FakeAsyncBackend(list(resps)) for name, resps in responses.items()}


def cmd_eval(args) -> int:
    # 1) 构建评测集（可选）
    # 仅在没有现成评测集时默认生成样本，避免评测命令覆盖已有标注。
    synthetic = args.synthetic
    if synthetic is None:
        synthetic = 0 if Path(args.benchmark).exists() or args.repo else 200
    if synthetic < 0:
        print("--synthetic 不能为负数", file=sys.stderr)
        return 1
    if synthetic or args.repo:
        from .datasets.pipeline import build_dataset

        token = None
        if args.token_file:
            token = Path(args.token_file).read_text(encoding="utf-8").strip()
        build_dataset(
            output=args.benchmark,
            synthetic_count=synthetic,
            repo=args.repo,
            token=token,
            pr_per_page=args.pr_per_page,
            seed=args.seed,
        )

    # 2) 加载评测集
    if not Path(args.benchmark).is_file():
        print(f"找不到评测集：{args.benchmark}", file=sys.stderr)
        return 1
    samples = load_samples(args.benchmark)
    if not samples:
        print(f"评测集为空：{args.benchmark}", file=sys.stderr)
        return 1

    # 3) 构造后端：默认离线 FakeAsyncBackend；指定 --model 时接真实模型
    backends: dict[str, object] = {}
    if args.model:
        from .backends import OpenAIAsyncBackend

        # 模型列表可用逗号分隔，跑多模型对比
        for name in [m.strip() for m in args.model.split(",") if m.strip()]:
            backends[name] = OpenAIAsyncBackend(
                api_key=args.api_key or None,
                base_url=args.base_url or None,
                model=name,
                timeout=args.timeout,
                min_interval=args.min_interval,
            )
    if not backends:
        backends["offline-demo"] = FakeAsyncBackend()

    # 4) 门禁
    thresholds = json.loads(args.thresholds) if args.thresholds else {"f1": 0.5}
    gate = QualityGate(thresholds)

    # 5) 异步评测 + 落盘
    store = RunStore(base_dir=args.runs_dir)
    result = evaluate_async(
        samples=samples,
        async_backends=backends,
        run_store=store,
        gate=gate,
        max_concurrency=args.concurrency,
        max_retries=args.retries,
        timeout=args.timeout,
        config={"benchmark": args.benchmark, "thresholds": thresholds, "seed": args.seed},
    )

    # 5.5) 生成归因看板
    if args.dashboard:
        from .dashboard import extract_from_report, extract_trend, write_dashboard

        dash_data = extract_from_report(result["report"])
        trend = extract_trend(store, metric="f1")
        dash_path = args.dashboard
        write_dashboard(dash_data, dash_path, trend=trend)
        print(f"\n归因看板已生成：{dash_path}")

    # 6) 输出
    report = result["report"]
    print(report.to_markdown())
    gate_result = result["gate_result"]
    if gate_result:
        print("\n## 质量门禁")
        print(f"通过：{'是' if gate_result.passed else '否'}（退出码 {gate_result.exit_code}）")
        for c in gate_result.checks:
            flag = "OK" if c["ok"] else "FAIL"
            value = c["value"] if c["value"] is not None else "missing"
            print(f"  [{flag}] {c['backend']} {c['metric']}={value} {c['operator']} {c['threshold']}")

    return gate_result.exit_code if gate_result else 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="creh", description="代码评审 Agent 工业级评测")
    sub = parser.add_subparsers(dest="cmd")

    p = sub.add_parser("eval", help="构建评测集并评测")
    p.add_argument("--benchmark", default="data/benchmark.jsonl")
    p.add_argument(
        "--synthetic", type=int, help="重建评测集的合成样本数。默认复用已有文件，无文件且无 --repo 时生成 200 条"
    )
    p.add_argument("--repo", default=None)
    p.add_argument("--pr-per-page", type=int, default=10)
    p.add_argument("--token-file", default=None)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--thresholds", default='{"f1": 0.5}')
    p.add_argument("--concurrency", type=int, default=8)
    p.add_argument("--retries", type=int, default=3)
    p.add_argument("--timeout", type=float, default=60.0)
    p.add_argument("--runs-dir", default="runs")
    p.add_argument("--dashboard", default=None, help="归因看板输出路径（如 dashboard.html）")
    p.add_argument("--model", default=None, help="真实模型名，逗号分隔跑多模型对比（如 deepseek-chat,qwen-plus）")
    p.add_argument("--api-key", default=None, help="模型 API key（也可用环境变量 OPENAI_API_KEY）")
    p.add_argument("--base-url", default=None, help="OpenAI 兼容服务的 base_url（如 https://api.deepseek.com/v1）")
    p.add_argument("--min-interval", type=float, default=0.0, help="两次调用的最小间隔（秒），用于限流")

    args = parser.parse_args()
    if args.cmd == "eval":
        sys.exit(cmd_eval(args))
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
