"""Named diagnostic conditions and the CLI exit-code contract."""

from enum import IntEnum, StrEnum


class ErrorCode(StrEnum):
    INPUT_ERROR = "INPUT_ERROR"
    UNSUPPORTED_LOCK_SCHEMA = "UNSUPPORTED_LOCK_SCHEMA"
    COUNT_LIMIT_REACHED = "COUNT_LIMIT_REACHED"
    RAW_SPAN_UNAVAILABLE = "RAW_SPAN_UNAVAILABLE"
    OUTPUT_WRITE_FAILURE = "OUTPUT_WRITE_FAILURE"


class ExitCode(IntEnum):
    OK = 0
    INPUT_ERROR = 2
    UNSUPPORTED_LOCK_SCHEMA = 3
    STRICT_ANALYSIS_FAILURE = 4
    OUTPUT_WRITE_FAILURE = 5


def exit_code_for(condition: ErrorCode | None = None, *, strict: bool = False) -> ExitCode:
    """Return the exit code for a completed analysis or a diagnostic condition."""
    if condition is None:
        return ExitCode.OK
    if condition in (ErrorCode.COUNT_LIMIT_REACHED, ErrorCode.RAW_SPAN_UNAVAILABLE):
        return ExitCode.STRICT_ANALYSIS_FAILURE if strict else ExitCode.OK
    return ExitCode[condition.name]
