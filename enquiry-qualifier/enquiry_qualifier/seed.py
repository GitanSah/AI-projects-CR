"""Load a dataset's demo enquiries into storage through the real workflow.

    python -m enquiry_qualifier.seed                       # DATASET (default arvotec_uc9), DATABASE_URL or ./data
    python -m enquiry_qualifier.seed --show                 # also print each result
The API calls seed_if_empty() at startup unless SEED_DEMO_DATA=false.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path


def seed_if_empty(service, store, dataset) -> list[str]:
    if os.getenv("SEED_DEMO_DATA", "true").lower() in {"0", "false", "no"}:
        return []
    # seed when nothing in storage belongs to this dataset's customers (e.g. first start,
    # or the database still holds records from another dataset)
    if any(r.enquiry.customer_id in service.customers for r in store.all()):
        return []
    return dataset.seed(service, store)


def build(dataset_name: str | None = None, database_url: str | None = None, data_dir: Path | None = None,
          analyzer_kind: str = "rule-based", **analyzer_kwargs):
    """Wire dataset + analyzer + storage + workflow. Shared by the API, the CLI and tests."""
    from .analyzers import get_analyzer
    from .datasets import load_dataset
    from .storage import build_storage
    from .workflow import QualificationService

    root = Path(__file__).resolve().parent.parent
    dataset = load_dataset(dataset_name or os.getenv("DATASET", "arvotec_uc9"))
    store, crm = build_storage(database_url, Path(data_dir or os.getenv("DATA_DIR", root / "data")))
    service = QualificationService(get_analyzer(analyzer_kind, domain=dataset.domain, **analyzer_kwargs),
                                   dataset.catalogue, dataset.customers, crm, domain=dataset.domain)
    return dataset, service, store


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default=None)
    ap.add_argument("--show", action="store_true")
    args = ap.parse_args()
    dataset, service, store = build(args.dataset, os.getenv("DATABASE_URL"))
    ids = dataset.seed(service, store)
    print(f"Seeded {len(ids)} enquiries from {dataset.name} into {store.kind} storage: {', '.join(ids)}")
    if args.show:
        for eid in ids:
            rec = store.get(eid)
            a = rec.current_analysis
            print(f"\n=== {eid} [{rec.status.value}] {rec.enquiry.subject}")
            print("  customer:", service.customer_of(rec).name, "| language:", a.language)
            print("  services:", rec.selected_service_ids)
            print("  facts:   ", {f.key: f.value for f in a.facts})
            print("  open:    ", [q.key for q in a.questions if not q.answered])
            print("  answered:", {q.key: q.answer for q in a.questions if q.answered})
            for f in a.flags:
                print(f"  flag [{f.severity}] {f.kind}{' ' + f.service_id if f.service_id else ''}: {f.message}")
            print("  blockers:", service.proceed_blockers(rec))


if __name__ == "__main__":
    main()
