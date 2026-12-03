"""Measure the analyzer against hand-labelled expectations (evaluation/expected_uc9.json).

    python -m enquiry_qualifier.evaluate                      # offline rule-based analyzer
    ANALYZER=gaik LLM_PROVIDER=azure python -m enquiry_qualifier.evaluate   # GAIK + LLM

Metrics per enquiry and overall:
  services   exact match of suggested catalogue services; precision / recall over all services
  open info  precision / recall of the missing-information questions still open
  flags      recall of expected business-rule flags (spam, not offered, eligibility, new customer...)
  route      the recommendation the system implies (proceed / ask_customer / close) vs expected
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .seed import build

ROOT = Path(__file__).resolve().parent.parent
EXPECTED = ROOT / "evaluation" / "expected_uc9.json"


def route(service, rec) -> str:
    a = rec.current_analysis
    if not rec.selected_service_ids or any(f.kind in ("spam", "not_offered") and not rec.selected_service_ids
                                           for f in a.flags):
        return "close"
    return "proceed" if not service.proceed_blockers(rec) else "ask_customer"


def flag_labels(rec) -> set[str]:
    out = set()
    for f in rec.current_analysis.flags:
        if f.kind == "eligibility" and f.severity == "blocker":
            out.add(f"eligibility_blocker:{f.service_id}")
        elif f.kind != "eligibility" and f.severity in ("warning", "blocker", "info"):
            out.add(f.kind)
    return out


def _pr(tp: int, fp: int, fn: int) -> tuple[float, float]:
    return (tp / (tp + fp) if tp + fp else 1.0, tp / (tp + fn) if tp + fn else 1.0)


def evaluate(analyzer_kind: str = "rule-based", **kwargs) -> dict:
    expected = {k: v for k, v in json.loads(EXPECTED.read_text(encoding="utf-8")).items() if not k.startswith("_")}
    with tempfile.TemporaryDirectory() as tmp:
        dataset, service, store = build("arvotec_uc9", None, Path(tmp), analyzer_kind, **kwargs)
        dataset.seed(service, store)
        rows, tot = [], {"s": [0, 0, 0], "q": [0, 0, 0], "f": [0, 0], "exact": 0, "route": 0}
        for eid, exp in expected.items():
            rec = store.get(eid)
            got_s, exp_s = set(rec.selected_service_ids), set(exp["services"])
            got_q = {q.key for q in rec.current_analysis.questions if not q.answered}
            exp_q = set(exp["open"])
            got_f, exp_f = flag_labels(rec), set(exp["flags"])
            r = route(service, rec)
            for key, got, want in (("s", got_s, exp_s), ("q", got_q, exp_q)):
                tot[key][0] += len(got & want)
                tot[key][1] += len(got - want)
                tot[key][2] += len(want - got)
            tot["f"][0] += len(exp_f & got_f)
            tot["f"][1] += len(exp_f)
            tot["exact"] += got_s == exp_s
            tot["route"] += r == exp["recommendation"]
            rows.append({"enquiry": eid, "services_ok": got_s == exp_s, "missing_services": sorted(exp_s - got_s),
                         "extra_services": sorted(got_s - exp_s), "missing_questions": sorted(exp_q - got_q),
                         "extra_questions": sorted(got_q - exp_q), "missed_flags": sorted(exp_f - got_f),
                         "route": r, "route_ok": r == exp["recommendation"]})
    n = len(expected)
    sp, sr = _pr(*tot["s"])
    qp, qr = _pr(*tot["q"])
    return {"analyzer": service.analyzer.name, "enquiries": n, "rows": rows,
            "services_exact": tot["exact"] / n, "services_precision": sp, "services_recall": sr,
            "questions_precision": qp, "questions_recall": qr,
            "flag_recall": tot["f"][0] / tot["f"][1] if tot["f"][1] else 1.0, "route_accuracy": tot["route"] / n}


def main() -> None:
    kind = os.getenv("ANALYZER", "rule-based")
    kwargs = {"provider": os.getenv("LLM_PROVIDER", "azure")} if kind != "rule-based" else {}
    res = evaluate(kind, **kwargs)
    print(f"Analyzer: {res['analyzer']} · {res['enquiries']} enquiries (GAIK UC9)\n")
    print("| Enquiry | Services | Questions | Flags | Route |")
    print("|---|---|---|---|---|")
    for r in res["rows"]:
        svc = "✓" if r["services_ok"] else f"✗ missing {r['missing_services']} extra {r['extra_services']}"
        q = "✓" if not (r["missing_questions"] or r["extra_questions"]) else \
            f"✗ missing {r['missing_questions']} extra {r['extra_questions']}"
        fl = "✓" if not r["missed_flags"] else f"✗ missed {r['missed_flags']}"
        print(f"| {r['enquiry']} | {svc} | {q} | {fl} | {'✓' if r['route_ok'] else '✗'} {r['route']} |")
    print(f"\nServices exact match {res['services_exact']:.0%} · precision {res['services_precision']:.0%} · "
          f"recall {res['services_recall']:.0%}")
    print(f"Missing-info questions precision {res['questions_precision']:.0%} · recall {res['questions_recall']:.0%}")
    print(f"Business-rule flag recall {res['flag_recall']:.0%} · routing accuracy {res['route_accuracy']:.0%}")


if __name__ == "__main__":
    main()
