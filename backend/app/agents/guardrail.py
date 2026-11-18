"""Guardrail & Fact-Check: numbers vs tool outputs (±tolerance), citation coverage,
advice language, disclaimer. Fails -> corrections back to the Synthesizer (max retries);
after that the report is sanitised and released with a visible fact-check note."""

import bisect
import json
import re
from collections.abc import Iterable
from typing import Any

from app.agents.base import load_prompt
from app.schemas.common import DISCLAIMER
from app.schemas.guardrail import GuardrailResult

NAME = "guardrail"

# --- number extraction --------------------------------------------------------------------

_NUM = re.compile(
    r"(?<![\w.])(?P<sign>[-+−–])?\s?(?:₹|Rs\.?\s?|US\$|\$)?\s?(?P<num>\d{1,3}(?:,\d{2,3})+|\d+)"
    r"(?P<dec>\.\d+)?(?![\w])"
)
_IGNORE = [
    re.compile(r"\[[^\]]*\]"),  # citations like [Doc, p. 4]
    re.compile(r"\b[A-Za-z]+[-/]?\d+[A-Za-z\d]*\b"),  # EMA200, RSI14, Q2, FY27, H-1B
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),  # ISO dates
    re.compile(
        r"\b\d{1,2}(?:st|nd|rd|th)?\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)"
        r"[a-z]*\.?,?\s+\d{4}\b",
        re.I,
    ),
    re.compile(
        r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?,?"
        r"\s+\d{4}\b",
        re.I,
    ),
    re.compile(r"\b\d{1,2}:\d{2}\b"),  # times
    re.compile(r"\b\d+[-\s](?:day|week|month|year|quarter|session)s?\b", re.I),  # windows
    re.compile(r"\bNIFTY\s?50\b|\bNIFTY\s?BANK\b", re.I),
]
_DISCLAIMER_LINE = re.compile(r"^.*for educational purposes only.*$", re.I | re.M)


def _value(m: re.Match[str]) -> tuple[float, int]:
    raw = m.group("num").replace(",", "") + (m.group("dec") or "")
    v = float(raw)
    if m.group("sign") in ("-", "−", "–"):
        v = -v
    return v, len(m.group("dec") or "") - (1 if m.group("dec") else 0)


def extract_numbers(text: str) -> list[tuple[str, float, int]]:
    """(surface text, value, decimals) for every checkable number in report text."""
    clean = _DISCLAIMER_LINE.sub(" ", text)
    for pat in _IGNORE:
        clean = pat.sub(" ", clean)
    out = []
    for m in _NUM.finditer(clean):
        v, d = _value(m)
        if d == 0 and (0 <= abs(v) <= 31 or 1990 <= abs(v) <= 2100):
            continue  # small counts / windows / years are not data points
        out.append((m.group(0).strip(), v, d))
    return out


def _walk(obj: Any) -> Iterable[float]:
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, int | float):
        yield float(obj)
    elif isinstance(obj, str):
        for m in _NUM.finditer(obj):
            yield _value(m)[0]
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _walk(v)
    elif isinstance(obj, list | tuple):
        for v in obj:
            yield from _walk(v)


def source_values(findings: dict[str, Any]) -> list[float]:
    """Sorted |values| from every tool result and metric in state (not LLM outputs)."""
    vals: set[float] = set()
    for f in findings.values():
        for v in _walk(f.get("evidence") or {}):
            vals.update({abs(v), abs(v) * 100, abs(v) / 100})  # fraction <-> percent
        for m in f.get("metrics") or []:
            for v in _walk(m.get("value")):
                vals.update({abs(v), abs(v) * 100, abs(v) / 100})
    return sorted(vals)


def verified(value: float, decimals: int, sources: list[float], tol_pct: float) -> bool:
    v = abs(value)
    window = max(v * tol_pct / 100, 0.5 * 10 ** (-decimals) + 1e-9)
    i = bisect.bisect_left(sources, v - window)
    return i < len(sources) and sources[i] <= v + window


# --- advice language ------------------------------------------------------------------------

ADVICE = [
    re.compile(p, re.I)
    for p in (
        r"\b(?:you\s+)?(?:should|must|may want to|consider|recommend(?:ed)?\s+to)\s+"
        r"(?:buy|sell|accumulate|hold|exit|book profits?|add)\b",
        r"\b(?:strong\s+)?(?:buy|sell|accumulate|hold)\s+(?:rating|call|recommendation|signal)\b",
        r"\b(?:target|price)\s+(?:price|target)\b",
        r"\bguarantee[ds]?\b",
        r"\bgood time to (?:buy|sell|invest|enter|exit)\b",
        r"\b(?:buy|accumulate)\s+on\s+dips\b",
        r"\bstop[- ]loss\b",
        r"\bwe recommend\b",
        r"\b(?:is|looks)\s+(?:a\s+)?(?:buy|sell)\b",
    )
]


def advice_phrases(text: str) -> list[str]:
    body = _DISCLAIMER_LINE.sub(" ", text)
    return sorted({m.group(0) for pat in ADVICE for m in pat.finditer(body)})


def strip_advice(markdown: str) -> str:
    """Remove sentences containing advice language (last-resort compliance)."""
    out_lines = []
    for line in markdown.splitlines():
        sentences = re.split(r"(?<=[.!?])\s+", line)
        kept = [s for s in sentences if not any(p.search(s) for p in ADVICE)]
        if kept or not line.strip():
            out_lines.append(" ".join(kept))
    return "\n".join(out_lines)


# --- citation coverage ------------------------------------------------------------------------

UNCITED_OK = {"sentiment"}  # derived from scored headlines; no single source to cite


def citation_coverage(report: dict[str, Any]) -> tuple[float, list[str]]:
    sections = [s["agent"] for s in report.get("sections", []) if s["agent"] not in UNCITED_OK]
    cited = {c.get("agent") for c in report.get("citations", [])}
    uncited = [a for a in sections if a not in cited]
    return (1.0 if not sections else round(1 - len(uncited) / len(sections), 3)), uncited


# --- check + node ---------------------------------------------------------------------------


def check(
    report: dict[str, Any], findings: dict[str, Any], tol_pct: float, revision: int = 0
) -> GuardrailResult:
    md = report.get("markdown", "")
    sources = source_values(findings)
    numbers = extract_numbers(md)
    bad = [s for s, v, d in numbers if not verified(v, d, sources, tol_pct)]
    advice = advice_phrases(md)
    coverage, uncited = citation_coverage(report)
    disclaimer = DISCLAIMER.lower() in md.lower()
    filings_uncited = "filings_rag" in uncited
    corrections = []
    if bad:
        corrections.append(
            "Unverified figures (remove or correct): " + ", ".join(dict.fromkeys(bad))
        )
    if advice:
        corrections.append("Remove advice language: " + "; ".join(advice))
    if filings_uncited:
        corrections.append("Filings content must keep its [document, page] citations.")
    passed = not bad and not advice and disclaimer and not filings_uncited
    return GuardrailResult(
        passed=passed,
        revision=revision,
        numbers_checked=len(numbers),
        numbers_verified=len(numbers) - len(bad),
        unverified=list(dict.fromkeys(bad)),
        advice_phrases=advice,
        citation_coverage=coverage,
        uncited_sections=uncited,
        disclaimer_present=disclaimer,
        corrections=([load_prompt(NAME).strip()] + corrections) if corrections else [],
    )


def release(report: dict[str, Any], result: GuardrailResult) -> dict[str, Any]:
    """Final report. If checks still fail after retries: strip advice, flag figures."""
    md = report["markdown"]
    if not result.passed:
        body, _, _ = md.rpartition("---")
        body = strip_advice(body or md).rstrip()
        if result.unverified:
            body += (
                "\n\n> **Fact-check:** these figures could not be matched to the source data "
                "and should be treated with caution: " + ", ".join(result.unverified) + "."
            )
        md = f"{body}\n\n---\n*{DISCLAIMER}*"
    summary = result.model_dump(exclude={"corrections"})
    summary["numeric_accuracy"] = round(result.numeric_accuracy, 4)
    return {**report, "markdown": md, "guardrail": summary}


def guardrail_node(state: dict[str, Any], tol_pct: float, max_retries: int) -> dict[str, Any]:
    report = state.get("report")
    if not report:
        return {}
    revision = int(state.get("revision") or 0)
    result = check(report, state.get("findings") or {}, tol_pct, revision)
    if result.passed or revision >= max_retries:
        result.final = True
        final = release(report, result)
        return {
            "guardrail": json.loads(result.model_dump_json()),
            "report": final,
            "corrections": [],
            "history": [
                {
                    "query": state.get("query"),
                    "intent": state.get("intent"),
                    "entities": state.get("entities"),
                    "title": final.get("title"),
                }
            ],
        }
    return {
        "guardrail": json.loads(result.model_dump_json()),
        "corrections": result.corrections,
        "revision": revision + 1,
    }


def after_guardrail(state: dict[str, Any]) -> str:
    g = state.get("guardrail") or {}
    return "end" if g.get("final") or not state.get("report") else "revise"
