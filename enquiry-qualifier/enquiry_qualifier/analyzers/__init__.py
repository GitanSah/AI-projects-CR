from .base import Analyzer, AnalysisDraft, finalize
from .rule_based import RuleBasedAnalyzer


def get_analyzer(kind: str = "auto", **kwargs) -> Analyzer:
    """'gaik' | 'rule-based' | 'auto' (gaik if installed and configured, else offline)."""
    if kind in ("gaik", "auto"):
        try:
            from .gaik_analyzer import GaikAnalyzer
            return GaikAnalyzer(**kwargs)
        except Exception:
            if kind == "gaik":
                raise
    return RuleBasedAnalyzer()


__all__ = ["Analyzer", "AnalysisDraft", "finalize", "RuleBasedAnalyzer", "get_analyzer"]
