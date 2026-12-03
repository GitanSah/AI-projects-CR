"""Exercises GaikAnalyzer against a stubbed `gaik` package (no network / API key).
Checks the adapter wiring + that guardrails catch a hallucinating model."""
import sys
import types
from pathlib import Path

from enquiry_qualifier.analyzers import finalize
from enquiry_qualifier.ingest import load_catalogue, load_enquiry_email
from enquiry_qualifier.models import Customer
from sample_data.make_sample_email import main as make_email

DATA = Path(__file__).resolve().parent.parent / "sample_data"
CALLS = {}


class FakeSchemaGenerator:
    def __init__(self, config, **kw):
        self.item_requirements = ["spec"]

    def generate_schema(self, user_requirements):
        CALLS["requirements"] = user_requirements
        return dict


class FakeDataExtractor:
    def __init__(self, config, **kw):
        pass

    def extract(self, extraction_model, requirements, user_requirements, documents):
        CALLS["document"] = documents[0]
        return [{
            "summary": "Customer relocating to Espoo, needs Wi-Fi and network.",
            "customer_needs": ["Wi-Fi coverage", "new network with firewall"],
            "matched_service_ids": ["[WIFI-02]", "NET-01", "AI-99"],      # AI-99 is invented
            "match_reasons": ["wifi", "network", "made up"],
            "user_count": "85", "user_count_evidence": "85 employees, most on laptops",
            "compliance_requirements": "NIS2", "compliance_requirements_evidence": "We must comply with NIS2",  # hallucinated quote
        }]


def _install_fake_gaik(monkeypatch):
    pkgs = {n: types.ModuleType(n) for n in
            ["gaik", "gaik.software_components", "gaik.software_components.extractor",
             "gaik.software_components.llm"]}
    pkgs["gaik.software_components.extractor"].SchemaGenerator = FakeSchemaGenerator
    pkgs["gaik.software_components.extractor"].DataExtractor = FakeDataExtractor
    pkgs["gaik.software_components.llm"].get_llm_config = lambda provider, **kw: {"provider": provider}
    for n, m in pkgs.items():
        monkeypatch.setitem(sys.modules, n, m)


def test_gaik_adapter_with_guardrails(monkeypatch, tmp_path):
    _install_fake_gaik(monkeypatch)
    from enquiry_qualifier.analyzers.gaik_analyzer import GaikAnalyzer

    catalogue = load_catalogue(DATA / "catalogue.json")
    enquiry = load_enquiry_email(make_email(tmp_path / "e.eml"), "C-1001")
    draft = GaikAnalyzer(provider="azure").draft(enquiry, Customer(customer_id="C-1001", name="NL"), catalogue)
    a = finalize(draft, catalogue, "gaik", source_text=enquiry.full_text())

    assert "site_count_evidence" in CALLS["requirements"]
    assert "CANDIDATE SERVICES" in CALLS["document"]
    assert [s.service_id for s in a.suggestions] == ["WIFI-02", "NET-01"]
    assert a.rejected_suggestions == ["AI-99"]
    assert a.fact("compliance_requirements").evidence == ""           # hallucinated quote stripped
    assert "site_count" in [q.key for q in a.questions]     # not stated -> asked
