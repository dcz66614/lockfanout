"""Read-only diagnostics for uv workspace conflicts."""

from .errors import ErrorCode, ExitCode, exit_code_for
from .report_model import (
    COUNT_NOTE,
    REPORT_SCHEMA,
    AnalysisReport,
    Attribution,
    ConflictDeclaration,
    ConflictGraph,
    CountStatus,
    DuplicateGroup,
    ReportAttribution,
    ReportConflicts,
    ReportInputs,
    ReportLockfile,
    ReportWorkspace,
    ScenarioCount,
    Selector,
    SelectorKind,
    WorkspaceMember,
)

__version__ = "1.0.0"

__all__ = [
    "__version__",
    "COUNT_NOTE",
    "REPORT_SCHEMA",
    "AnalysisReport",
    "Attribution",
    "ConflictDeclaration",
    "ConflictGraph",
    "CountStatus",
    "DuplicateGroup",
    "ErrorCode",
    "ExitCode",
    "ReportAttribution",
    "ReportConflicts",
    "ReportInputs",
    "ReportLockfile",
    "ReportWorkspace",
    "ScenarioCount",
    "Selector",
    "SelectorKind",
    "WorkspaceMember",
    "exit_code_for",
]
