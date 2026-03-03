from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from typing import Optional


@dataclass
class DiscoveryResult:
    source: str
    raw_title: str
    confidence: float
    growth_indicator: Optional[str] = None
    category_context: Optional[str] = None
    metadata: dict = field(default_factory=dict)


@dataclass
class MetricResult:
    source: str
    topic_id: int
    metric_name: str
    metric_value: float
    metadata: dict
    snapshot_date: date


class BaseSource(ABC):
    @abstractmethod
    def discover(self) -> list[DiscoveryResult]:
        pass

    @abstractmethod
    def measure(
        self, topic_id: int, topic_slug: str, aliases: list[str]
    ) -> list[MetricResult]:
        pass

    @abstractmethod
    def health_check(self) -> dict:
        pass
