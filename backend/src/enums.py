from enum import StrEnum


class Role(StrEnum):
    ANALYST = "analyst"
    REVIEWER = "reviewer"
    READER = "reader"


class RunState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class Verdict(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"


class ComparisonStatus(StrEnum):
    ACTIVE = "active"
    VOIDED = "voided"


class AcceptanceStatus(StrEnum):
    ACCEPTED = "accepted"
    BLOCKED = "blocked"


class RecheckStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
