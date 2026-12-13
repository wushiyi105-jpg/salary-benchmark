# 薪酬对标

薪酬数据库工具. This repository is an independent task tool for the "HR/招聘" domain, not a generic chat wrapper.

## Stage

Stage A: original repository skeleton. The runtime model path is not implemented yet. The CLI and Web entry points currently validate input, summarize deterministic facts, and emit a `model_pending` draft only. Stage B will add the real model call, confirmation, persistence, and export.

## Core model task

> 结合岗位职责与核算分位解释可比性并选择对标样本

Formal artifact: 薪酬分位对照说明

The model performs semantic judgement, evidence selection, attribution, routing, or generation. Amounts, ratios, thresholds, and eligibility are computed by code first and cannot be rewritten by the model. Missing model configuration, timeouts, invalid output, and unknown references keep an explicit failure state; they never fabricate success.

## Quick start

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
python -m salary_benchmark intake --input examples/salary-benchmark-case.json --out draft.json
uvicorn salary_benchmark.iface.web:app --reload
```

## Author

Arabella Windsor · GitHub @wushiyi105-jpg · BeatrizHeinbach@outlook.com
