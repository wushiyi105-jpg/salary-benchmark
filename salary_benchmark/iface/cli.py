"""Typer command line for salary_benchmark."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from salary_benchmark import __version__
from salary_benchmark.domain.ai_settings import (
    apply_env,
    clear_key,
    probe_saved,
    save_settings,
    settings_view,
)
from salary_benchmark.domain.engine import (
    CaseValidationError,
    ConfirmedVersionError,
    EditsRejected,
    GateFailure,
    StatementNotFound,
    apply_edits,
    build_draft,
    confirm_statement,
    load_case,
    run_agent_card,
    run_statement,
)
from salary_benchmark.domain.facts import FactsError
from salary_benchmark.domain.model import (
    ModelConfigError,
    ModelHTTPError,
    ModelOutputError,
    ModelTimeout,
)
from salary_benchmark.domain.plan import PlanError
from salary_benchmark.domain.store import Store

app = typer.Typer(help="薪酬对标：算分位、看定位，做薪酬数据库而不是招聘渠道")
console = Console()


@app.command()
def intake(
    input_path: Annotated[Path, typer.Option("--input", "-i", exists=True, dir_okay=False)],
    out: Annotated[Path, typer.Option("--out", "-o", dir_okay=False)],
) -> None:
    """Validate a case and write a model-pending draft."""
    try:
        case = load_case(input_path)
        draft = build_draft(case)
    except (CaseValidationError, json.JSONDecodeError, OSError) as exc:
        console.print(f"[red]输入无效：{exc}[/red]")
        raise typer.Exit(2) from exc
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(draft, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    console.print(f"[green]已写出草稿：{out}[/green]")
    console.print("状态：model_pending（尚未调用模型）")


@app.command()
def run(
    input_path: Annotated[Path, typer.Option("--input", "-i", exists=True, dir_okay=False)],
    sheet: Annotated[Path | None, typer.Option("--sheet", "-s", dir_okay=False)] = None,
) -> None:
    """Call the runtime model, gate the output and persist the statement."""
    apply_env()
    try:
        case = load_case(input_path)
        result = run_statement(case, store=Store())
    except (CaseValidationError, FactsError, json.JSONDecodeError, OSError) as exc:
        console.print(f"[red]输入无效：{exc}[/red]")
        raise typer.Exit(2) from exc
    except ModelConfigError as exc:
        console.print(f"[red]模型未配置：{exc}[/red]")
        raise typer.Exit(3) from exc
    except ModelOutputError as exc:
        console.print(f"[red]模型输出不合法：{exc}[/red]")
        raise typer.Exit(4) from exc
    except GateFailure as exc:
        console.print(f"[red]门禁未通过：{', '.join(exc.gate['failed'])}[/red]")
        raise typer.Exit(5) from exc
    if sheet is not None:
        sheet.parent.mkdir(parents=True, exist_ok=True)
        sheet.write_text(result["markdown"], encoding="utf-8")
    counts = result["facts"]["counts"]
    recommended = result["facts"]["recommended"]
    stance = result["facts"]["stance"]
    console.print(f"[green]对照说明完成：{result['digests']['review_id']}[/green]")
    console.print(
        f"样本 {counts['recommended_n']} 条，采用口径 {recommended['label']}，"
        f"P25 {recommended['p25']} / P50 {recommended['p50']} / "
        f"P75 {recommended['p75']} 万元，定位 {stance['label']}"
    )
    console.print(f"门禁 {result['gate']['checks_count']} 项全部通过")


@app.command()
def agent(
    input_path: Annotated[Path, typer.Option("--input", "-i", exists=True, dir_okay=False)],
    sheet: Annotated[Path | None, typer.Option("--sheet", "-s", dir_okay=False)] = None,
) -> None:
    """Let the runtime model read evidence tools first, then submit the statement."""
    apply_env()
    try:
        case = load_case(input_path)
        result = run_agent_card(case, store=Store())
    except (CaseValidationError, FactsError, json.JSONDecodeError, OSError) as exc:
        console.print(f"[red]输入无效：{exc}[/red]")
        raise typer.Exit(2) from exc
    except ModelConfigError as exc:
        console.print(f"[red]模型未配置：{exc}[/red]")
        raise typer.Exit(3) from exc
    except ModelOutputError as exc:
        console.print(f"[red]模型输出不合法：{exc}[/red]")
        raise typer.Exit(4) from exc
    except (PlanError, GateFailure) as exc:
        console.print(f"[red]计划或门禁未通过：{exc}[/red]")
        raise typer.Exit(5) from exc
    if sheet is not None:
        sheet.parent.mkdir(parents=True, exist_ok=True)
        sheet.write_text(result["markdown"], encoding="utf-8")
    plan = result["record"]["payload"].get("plan") or {}
    console.print(f"[green]对照说明完成：{result['digests']['review_id']}[/green]")
    console.print(
        f"工具 {plan.get('tool_calls')} 次 / {plan.get('step_count')} 步，"
        f"门禁 {result['gate']['checks_count']} 项全部通过"
    )


@app.command("settings-show")
def settings_show() -> None:
    """Show the saved BYOK settings with a masked key."""
    console.print(json.dumps(settings_view(), ensure_ascii=False, indent=2))


@app.command("settings-set")
def settings_set(
    base_url: Annotated[str, typer.Option("--base-url")],
    model: Annotated[str, typer.Option("--model")],
    api_key: Annotated[str | None, typer.Option("--api-key")] = None,
) -> None:
    """Save BYOK settings to the local single-row store."""
    console.print(json.dumps(save_settings(base_url, model, api_key), ensure_ascii=False, indent=2))


@app.command("settings-clear")
def settings_clear() -> None:
    """Clear the saved API key."""
    console.print(json.dumps(clear_key(), ensure_ascii=False, indent=2))


@app.command("settings-probe")
def settings_probe() -> None:
    """Send the smallest possible request to prove the saved key works."""
    try:
        console.print(json.dumps(probe_saved(), ensure_ascii=False, indent=2))
    except (ModelConfigError, ModelOutputError, ModelTimeout, ModelHTTPError) as exc:
        console.print(f"[red]连通失败：{exc}[/red]")
        raise typer.Exit(3) from exc


@app.command()
def show(review_id: Annotated[str, typer.Argument()]) -> None:
    """Print the stored markdown statement."""
    stored = Store().get(review_id)
    if stored is None:
        console.print(f"[red]未找到对照说明：{review_id}[/red]")
        raise typer.Exit(1)
    console.print(stored["markdown"])


@app.command()
def export(
    review_id: Annotated[str, typer.Argument()],
    out: Annotated[Path, typer.Option("--out", "-o", dir_okay=False)],
) -> None:
    """Export the stored markdown statement to a file."""
    stored = Store().get(review_id)
    if stored is None:
        console.print(f"[red]未找到对照说明：{review_id}[/red]")
        raise typer.Exit(1)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(stored["markdown"], encoding="utf-8")
    console.print(f"[green]已导出：{out}[/green]")


@app.command()
def revise(
    review_id: Annotated[str, typer.Argument()],
    patch: Annotated[Path, typer.Option("--patch", "-p", exists=True, dir_okay=False)],
) -> None:
    """Apply a JSON patch to an unconfirmed statement and re-run the gates."""
    try:
        payload = json.loads(patch.read_text(encoding="utf-8"))
        result = apply_edits(review_id, payload, store=Store())
    except (StatementNotFound, ConfirmedVersionError, EditsRejected) as exc:
        console.print(f"[red]无法修订：{exc}[/red]")
        raise typer.Exit(1) from exc
    except GateFailure as exc:
        console.print(f"[red]修订后门禁未通过：{', '.join(exc.gate['failed'])}[/red]")
        raise typer.Exit(5) from exc
    console.print(f"[green]新版本：{result['digests']['review_id']}（v{result['version']}）[/green]")


@app.command()
def confirm(review_id: Annotated[str, typer.Argument()]) -> None:
    """Confirm a statement after verifying its digest."""
    try:
        stored = confirm_statement(review_id, store=Store())
    except StatementNotFound as exc:
        console.print(f"[red]未找到对照说明：{review_id}[/red]")
        raise typer.Exit(1) from exc
    console.print(f"[green]已确认：{stored['review_id']}（v{stored['version']}）[/green]")


@app.command()
def history() -> None:
    """List stored statements with status and version."""
    store = Store()
    records = store.list_statements()
    if not records:
        console.print("暂无记录")
        return
    for record in records:
        console.print(
            f"{record['review_id']} v{record['version']} {record['status']} "
            f"样本{record['sample_count']} P50={record['p50']} {record['updated_at']}"
        )
    summary = store.summary()
    console.print(f"合计 {summary['statements']} 条，已确认 {summary['confirmed']} 条")


@app.command()
def doctor() -> None:
    """Report package, sample and database availability."""
    sample = Path(__file__).resolve().parents[2] / "examples" / "salary-benchmark-case.json"
    console.print(f"package=salary_benchmark version={__version__}")
    console.print(f"sample={'ok' if sample.exists() else 'missing'} path={sample}")
    console.print(f"db={Store().path}")
    if not sample.exists():
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
