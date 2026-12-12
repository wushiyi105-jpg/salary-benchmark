"""Runtime LLM transport and output parsing for salary_benchmark."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from salary_benchmark.domain.spec import FORBIDDEN_PHRASES, LIMITS, OUTPUT_KEYS

SYSTEM_PROMPT = """你是一名薪酬分析助手，服务对象是 HR 与业务负责人。这是一个薪酬数据库工具：
程序已经按城市系数折算样本、按口径算出 P25/P50/P75 分位、当前年包定位与涨幅差，
你只负责解释每个样本的可比性、说明排除样本为什么不比、把定位与涨幅空间讲清楚。

必须只输出一个 JSON 对象，键固定为 summary、sample_rows、excluded、positioning、checks、risks。

硬规则：
1. 所有分位、样本数、年包、涨幅百分比必须逐字照抄输入事实，不得四舍五入、不得自造样本编号。
2. summary（{smin}-{smax} 字）必须写明「样本 N 条」「采用口径：X」
   「P25 X 万元」「P50 X 万元」「P75 X 万元」「当前年包 X 万元」
   「定位：低于 P25/P25-P50/P50-P75/高于 P75」「距 P50 X%」。
3. sample_rows（{rmin}-{rmax} 条）只覆盖推荐口径内的样本，每条键固定为
   sample_id、comparability、quote：
   - sample_id 必须是推荐口径 sample_ids 里的编号；
   - comparability（{cmin}-{cmax} 字）说明职责重合、职级对应或城市折算中的可比点；
   - quote（{qmin}-{qmax} 字）必须是该样本 responsibilities 的原文连续片段，逐字照抄，
     不得改写、不得拼接、不得引用其他样本的职责。
4. excluded 必须覆盖程序排除的每一条样本，键固定为 sample_id、reason，
   reason（{xmin}-{xmax} 字）说明为什么不可比，不得把被排除样本写进 sample_rows。
5. positioning {pmin}-{pmax} 条，每条 {ptmin}-{ptmax} 字，解释分位定位与涨幅空间，
   必须出现 P25/P50/P75 或百分比数字，不得给出新的分位。
6. checks {kmin}-{kmax} 条，每条 {ktmin}-{ktmax} 字，写需要 HR 或业务方确认的动作
   （如年包口径是否含年终奖与股权、职级映射是否一致）。
7. risks {wmin}-{wmax} 条，每条 {wtmin}-{wtmax} 字，说明保留风险、数据时效或口径风险。
8. 禁止出现：{forbidden}。
9. 不得承诺涨薪结果，不得把低于 P25 写成达标，不得遗漏程序提示的问题。"""


class ModelConfigError(RuntimeError):
    """Raised when the model endpoint is not configured."""


class ModelTimeout(RuntimeError):
    """Raised when the upstream model call exceeds its deadline."""


class ModelHTTPError(RuntimeError):
    """Raised when the upstream model returns a non-2xx response."""


class ModelOutputError(RuntimeError):
    """Raised when the model output cannot be parsed into the required schema."""


@dataclass(frozen=True)
class ModelConfig:
    base_url: str
    model: str
    api_key: str
    timeout_seconds: float = 30.0

    @classmethod
    def from_env(cls) -> ModelConfig:
        base_url = os.environ.get("LLM_BASE_URL", "").strip()
        model = os.environ.get("LLM_MODEL", "").strip()
        api_key = os.environ.get("LLM_API_KEY", "").strip()
        if not base_url or not model:
            raise ModelConfigError("LLM_BASE_URL and LLM_MODEL must be configured")
        raw_timeout = os.environ.get("LLM_TIMEOUT_SECONDS", "30").strip() or "30"
        try:
            timeout = float(raw_timeout)
        except ValueError as exc:
            raise ModelConfigError("LLM_TIMEOUT_SECONDS must be numeric") from exc
        return cls(
            base_url=base_url.rstrip("/"),
            model=model,
            api_key=api_key,
            timeout_seconds=timeout,
        )


def build_messages(facts: dict[str, Any]) -> list[dict[str, str]]:
    """Build a single-shot prompt that carries the deterministic benchmark facts."""
    system = SYSTEM_PROMPT.format(
        smin=LIMITS["summary_min"],
        smax=LIMITS["summary_max"],
        rmin=LIMITS["rows_min"],
        rmax=LIMITS["rows_max"],
        cmin=LIMITS["comparability_min"],
        cmax=LIMITS["comparability_max"],
        qmin=LIMITS["quote_min"],
        qmax=LIMITS["quote_max"],
        xmin=LIMITS["excluded_reason_min"],
        xmax=LIMITS["excluded_reason_max"],
        pmin=LIMITS["positioning_min"],
        pmax=LIMITS["positioning_max"],
        ptmin=LIMITS["positioning_text_min"],
        ptmax=LIMITS["positioning_text_max"],
        kmin=LIMITS["check_min"],
        kmax=LIMITS["check_max"],
        ktmin=LIMITS["check_text_min"],
        ktmax=LIMITS["check_text_max"],
        wmin=LIMITS["risk_min"],
        wmax=LIMITS["risk_max"],
        wtmin=LIMITS["risk_text_min"],
        wtmax=LIMITS["risk_text_max"],
        forbidden="、".join(FORBIDDEN_PHRASES),
    )
    payload = {
        "as_of": facts["as_of"],
        "target": facts["target"],
        "cities": [
            {"city": city, "coefficient": coefficient}
            for city, coefficient in facts["table"].items()
        ],
        "calibers": facts["calibers"],
        "recommended": facts["recommended"],
        "stance": facts["stance"],
        "eligible_samples": [
            {
                "sample_id": sample["sample_id"],
                "city": sample["city"],
                "level": sample["level"],
                "normalized": sample["normalized"],
                "weight": sample["weight"],
                "age_days": sample["age_days"],
                "responsibilities": sample["responsibilities"],
                "overlap_terms": sample["overlap_terms"],
            }
            for sample in facts["eligible"]
        ],
        "excluded_samples": [
            {
                "sample_id": sample["sample_id"],
                "exclude_code": sample["exclude_code"],
                "exclude_label": sample["exclude_label"],
                "exclude_reason": sample["exclude_reason"],
            }
            for sample in facts["excluded"]
        ],
        "problems": facts["problems"],
        "counts": facts["counts"],
    }
    user = (
        "以下是程序算好的城市折算、三口径分位与当前定位，请据此输出薪酬分位对照说明 JSON。"
        "分位、样本数、年包与涨幅必须照抄，职责引文必须逐字。\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


class HttpTransport:
    """One-shot chat-completions client with explicit failure modes."""

    def __init__(self, config: ModelConfig) -> None:
        self.config = config
        self.requests = 0

    def complete(self, messages: list[dict[str, str]]) -> dict[str, Any]:
        body = json.dumps(
            {"model": self.config.model, "messages": messages, "temperature": 0},
            ensure_ascii=False,
        ).encode("utf-8")
        request = urllib.request.Request(
            f"{self.config.base_url}/chat/completions",
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.config.api_key}",
            },
        )
        self.requests += 1
        try:
            with urllib.request.urlopen(request, timeout=self.config.timeout_seconds) as response:
                raw = response.read()
        except TimeoutError as exc:
            raise ModelTimeout("model call timed out") from exc
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:200]
            raise ModelHTTPError(f"model returned HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                raise ModelTimeout("model call timed out") from exc
            raise ModelHTTPError(f"model endpoint unreachable: {exc.reason}") from exc
        try:
            envelope = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ModelOutputError("model response is not JSON") from exc
        return parse_envelope(envelope)


def probe_model(config: ModelConfig | None = None) -> dict[str, Any]:
    """Send the smallest possible chat call to prove the saved key works."""
    config = config or ModelConfig.from_env()
    transport = HttpTransport(config)
    raw = transport.complete([{"role": "user", "content": 'Return JSON {"ok": true} only.'}])
    return {"status": "ok", "requests": transport.requests, "reply_keys": sorted(raw)}


def parse_envelope(envelope: Any) -> dict[str, Any]:
    if not isinstance(envelope, dict):
        raise ModelOutputError("envelope must be an object")
    choices = envelope.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ModelOutputError("envelope.choices must be a non-empty array")
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str) or not content.strip():
        raise ModelOutputError("message content must be a non-empty string")
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ModelOutputError(f"model content is not JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ModelOutputError("model content must be a JSON object")
    return parsed


def parse_output(payload: Any) -> dict[str, Any]:
    """Validate the top-level key set; deeper checks live in the gate."""
    if not isinstance(payload, dict):
        raise ModelOutputError("model output must be an object")
    keys = set(payload)
    missing = [key for key in OUTPUT_KEYS if key not in keys]
    extra = sorted(keys - set(OUTPUT_KEYS))
    if missing:
        raise ModelOutputError(f"model output missing keys: {missing}")
    if extra:
        raise ModelOutputError(f"model output has unexpected keys: {extra}")
    for key in ("sample_rows", "positioning", "checks", "risks"):
        if not isinstance(payload[key], list) or not payload[key]:
            raise ModelOutputError(f"{key} must be a non-empty array")
    if not isinstance(payload["excluded"], list):
        raise ModelOutputError("excluded must be an array")
    if not isinstance(payload["summary"], str) or not payload["summary"].strip():
        raise ModelOutputError("summary must be a non-empty string")
    return payload
