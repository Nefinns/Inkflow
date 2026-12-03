from dataclasses import replace
from threading import Barrier

from backend.providers.base import ProviderError
from backend.schemas import AnalysisIn
from backend.service import Service
from conftest import TestIndex, TestProvider


class SynchronizedProvider(TestProvider):
    def __init__(self):
        super().__init__()
        self.specialists = Barrier(3)
        self.first_review = set()

    def infer(self, *, role, context, **kwargs):
        if role in {"editor", "narrativo", "editorial"} and role not in self.first_review:
            assert context["plan"]["priorities"] == ["Concordancia"]
            self.first_review.add(role)
            self.specialists.wait(timeout=5)
            if role == "narrativo":
                raise ProviderError("test", "Repetir narrativo", repairable=True)
        return super().infer(role=role, context=context, **kwargs)


def test_specialists_overlap_and_retry_only_failed_role(settings, source):
    provider = SynchronizedProvider()
    with_review_workers = replace(settings, review_workers=3, max_repairs=1)
    studio = Service(with_review_workers, provider, TestIndex())
    try:
        result = studio.start(AnalysisIn(source_version_id=source["id"], mode="controlada"))
        traces = studio.repo.metrics(result["analysis_id"])
    finally:
        studio.close()
    assert result["phase"] == "decisiones"
    assert result["cycle"] == 1
    assert [trace["role"] for trace in traces if trace["cycle"] == 1] == ["narrativo", "supervisor"]
    assert [trace["role"] for trace in traces if trace["status"] == "error"] == ["narrativo"]
