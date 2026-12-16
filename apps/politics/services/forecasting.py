"""Government-formation forecast model (methodology 1.0).

The model is deliberately small and transparent: seats are counted from
verified parliamentary membership records, bloc arithmetic is driven by
analyst assumptions, and the probability is a logistic function of the
distance between a bloc's seat share and the majority threshold.
"""
from dataclasses import dataclass

from django.conf import settings


@dataclass(frozen=True)
class ForecastModel:
    version: str
    majority_threshold: float
    logistic_slope: float

    def probability(self, bloc_share: float, threshold: float | None = None) -> float:
        import math

        threshold = self.majority_threshold if threshold is None else threshold
        exponent = self.logistic_slope * (bloc_share - threshold)
        exponent = max(-60.0, min(60.0, exponent))
        return 1.0 / (1.0 + math.exp(-exponent))


def describe_model() -> dict:
    assumptions = settings.FORECAST_DEFAULT_ASSUMPTIONS
    return {
        "version": settings.FORECAST_METHODOLOGY_VERSION,
        "majority_threshold": assumptions.get("majority_threshold", 0.5),
        "logistic_slope": assumptions.get("logistic_slope", 12.0),
    }


def get_model(**overrides) -> ForecastModel:
    defaults = describe_model()
    defaults.update({k: v for k, v in overrides.items() if v is not None})
    return ForecastModel(**defaults)
