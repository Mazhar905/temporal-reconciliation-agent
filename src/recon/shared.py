"""Data classes passed between the workflow and activities (must be serializable)."""
from dataclasses import dataclass, field

TASK_QUEUE = "recon-agent"


@dataclass
class ReconSummary:
    day: str
    recharges: int
    matched: int
    missing_payment: int
    amount_mismatch: int
    duplicate_payment: int
    value_at_risk_pkr: float

    @property
    def issues(self) -> int:
        return self.missing_payment + self.amount_mismatch + self.duplicate_payment


@dataclass
class LLMRequest:
    system: str
    messages: list[dict]
    tools: list[dict]


@dataclass
class LLMResponse:
    stop_reason: str
    content: list[dict]


@dataclass
class ToolCall:
    name: str
    input: dict
    day: str


@dataclass
class Report:
    severity: str = "none"
    headline: str = ""
    findings: list[str] = field(default_factory=list)
    likely_causes: list[str] = field(default_factory=list)
    recommended_actions: list[str] = field(default_factory=list)


@dataclass
class Ticket:
    workflow_id: str
    summary: ReconSummary
    report: Report
    approved_by: str
