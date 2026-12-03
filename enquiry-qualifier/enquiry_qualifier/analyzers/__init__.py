from .base import Analyzer, AnalysisDraft, finalize
from .rule_based import RuleBasedAnalyzer


def get_analyzer(kind: str = "auto", domain=None, **kwargs) -> Analyzer:
    """'gaik' | 'rule-based' | 'auto' (gaik if installed and configured, else offline).

    With a domain pack, the offline analyzer uses the domain's keywords and patterns."""
    if kind in ("gaik", "auto"):
        try:
            from .gaik_analyzer import GaikAnalyzer
            return GaikAnalyzer(domain=domain, **kwargs)
        except Exception:
            if kind == "gaik":
                raise
    from ..domains import Domain
    if domain is not None and type(domain) is not Domain:
        from .domain_rules import DomainRuleAnalyzer
        return DomainRuleAnalyzer(domain)
    return RuleBasedAnalyzer()


__all__ = ["Analyzer", "AnalysisDraft", "finalize", "RuleBasedAnalyzer", "get_analyzer"]
