"""Compare two saved answer-evaluation runs without provider calls."""

import argparse
import html
import json
from pathlib import Path


def load_run(path: Path) -> dict:
    """Read a versioned run and reject malformed or duplicate cases."""
    if path.is_dir():
        files = sorted(path.glob("*.json"))
        if not files:
            raise ValueError(f"{path}: no case JSON files")
        rows = [json.loads(file.read_text()) for file in files]
        models = {row.get("answer_model") for row in rows}
        judges = {row.get("judge_model") for row in rows}
        if len(models) != 1 or len(judges) != 1:
            raise ValueError(f"{path}: inconsistent model or judge")
        for row in rows:
            row["status"] = (
                "passed"
                if row.get("passed") is True
                else "failed"
                if row.get("passed") is False
                else "unknown"
            )
        data = {
            "format_version": 1,
            "run_id": f"legacy {path.name}",
            "answer_model": next(iter(models)),
            "judge_model": next(iter(judges)),
            "cases": rows,
        }
    else:
        data = json.loads(path.read_text())
    if not isinstance(data, dict) or data.get("format_version") != 1:
        raise ValueError(f"{path}: expected an answer run with format_version 1")
    if not isinstance(data.get("cases"), list) or not data["cases"]:
        raise ValueError(f"{path}: cases must be a nonempty list")
    ids = [case.get("id") for case in data["cases"] if isinstance(case, dict)]
    if len(ids) != len(data["cases"]) or any(not isinstance(i, str) or not i for i in ids):
        raise ValueError(f"{path}: every case needs an ID")
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path}: duplicate case IDs")
    return data


def cell(value: object) -> str:
    """Escape a value for a Markdown table cell."""
    return str(value).replace("|", "\\|").replace("\n", " ").replace("\r", " ")


def score(case: dict, metric: str) -> str:
    """Format a recorded metric or an explicit unavailable value."""
    value = case.get("metrics", {}).get(metric, {}).get("score")
    return f"{value:.3f}" if isinstance(value, (int, float)) else "—"


def summary(run: dict) -> str:
    """Summarize completed cases and available usage without inventing costs."""
    cases = run["cases"]
    passed = sum(c.get("status") == "passed" for c in cases)
    complete = sum(c.get("status") in ("passed", "failed") for c in cases)
    usages = [u for c in cases for u in c.get("usage", [])]
    metrics = [m for c in cases for m in c.get("metrics", {}).values()]
    costs = [m.get("cost_usd") for m in metrics]
    cost = (
        f"${sum(costs):.6f}"
        if costs and all(isinstance(c, (int, float)) for c in costs)
        else "unavailable"
    )
    usage = (
        (
            f"{sum(u.get('input_tokens', 0) for u in usages)}/"
            f"{sum(u.get('output_tokens', 0) for u in usages)}"
        )
        if usages
        else "unavailable"
    )
    return (
        f"{passed}/{len(cases)} passed; {complete} completed; "
        f"recorded assistant input/output tokens: {usage}; recorded judge estimate: {cost}"
    )


def quoted(value: object) -> str:
    """Render saved text safely inside a Markdown blockquote."""
    if not isinstance(value, str) or not value.strip():
        return "> Not recorded."
    return "\n".join("> " + html.escape(line, quote=False) for line in value.splitlines())


def compare(left: dict, right: dict) -> str:
    """Create a transparent side-by-side report, flagging mismatched inputs."""
    warnings = []
    for key in (
        "judge_model",
        "scenario_sha256",
        "dataset_sha256",
        "pipeline_fingerprint",
        "retrieval_top_k",
    ):
        if not left.get(key) or not right.get(key) or left[key] != right[key]:
            warnings.append(f"{key} differs or is unavailable; results may not be comparable.")
    a = {c["id"]: c for c in left["cases"]}
    b = {c["id"]: c for c in right["cases"]}
    lines = ["# Answer evaluation comparison", ""]
    for label, run in (("A", left), ("B", right)):
        lines += [
            f"**{label}:** {cell(run.get('answer_model', 'unknown'))}; judge: {cell(run.get('judge_model', 'unknown'))}; run: {cell(run.get('run_id', 'unknown'))}",
            f"{summary(run)}.",
            "",
        ]
    if warnings:
        lines += ["**Comparability warnings:**", "", *[f"- {w}" for w in warnings], ""]
    lines += [
        "| Scenario | A status | B status | A faithfulness | B faithfulness | A correctness | B correctness | A relevancy | B relevancy | A citations | B citations |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |",
    ]
    for key in sorted(a.keys() | b.keys()):
        x, y = a.get(key, {}), b.get(key, {})

        def status(row):
            return row.get("status", "missing") + (
                "; teardown error" if row.get("teardown_error") else ""
            )

        def citation(row):
            value = row.get("citations_available")
            return "yes" if value is True else "no" if value is False else "—"

        lines.append(
            f"| {cell(key)} | {cell(status(x))} | {cell(status(y))} | {score(x, 'Faithfulness')} | {score(y, 'Faithfulness')} | {score(x, 'Scenario correctness [GEval]')} | {score(y, 'Scenario correctness [GEval]')} | {score(x, 'Answer Relevancy')} | {score(y, 'Answer Relevancy')} | {citation(x)} | {citation(y)} |"
        )
    lines += ["", "## Scenario details", ""]
    for key in sorted(a.keys() | b.keys()):
        x, y = a.get(key, {}), b.get(key, {})
        lines += ["<details>", f"<summary>{html.escape(key)}</summary>", ""]
        for field, title in (("question", "Question"), ("expected", "Expected behavior")):
            first, second = x.get(field), y.get(field)
            if first and second and first != second:
                lines += [
                    f"**{title} — A**",
                    "",
                    quoted(first),
                    "",
                    f"**{title} — B**",
                    "",
                    quoted(second),
                    "",
                ]
            else:
                lines += [f"**{title}**", "", quoted(first or second), ""]
        for label, run, row in (("A", left, x), ("B", right, y)):
            lines += [
                f"**{label} — {cell(run.get('answer_model', 'unknown'))}**",
                "",
                "Response:",
                "",
                quoted(row.get("answer")),
                "",
            ]
            metrics = row.get("metrics") or {}
            if metrics:
                for name, metric in metrics.items():
                    lines += [
                        f"{cell(name)} ({score(row, name)}):",
                        "",
                        quoted(
                            metric.get("reason")
                            or (f"Judge error: {metric['error']}" if metric.get("error") else None)
                        ),
                        "",
                    ]
            else:
                lines += ["Judge reasons: not recorded.", ""]
            if row.get("error"):
                lines += ["Error:", "", quoted(row["error"]), ""]
        lines += ["</details>", ""]
    lines += [
        "",
        "Scores and reasons are judge assessments; review them against the evidence. Judge cost is DeepEval's estimate for recorded metrics only; assistant and embedding costs are excluded. Missing cases and early errors may have unrecorded usage. Different configuration, model versions, or prompts may affect comparability even when hashes match.",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    """Read two run JSON files and write a Markdown comparison."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("left", type=Path)
    parser.add_argument("right", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = compare(load_run(args.left), load_run(args.right))
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
        parser.error(str(error))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report)
    print(f"Comparison: {args.output}")


if __name__ == "__main__":
    main()
