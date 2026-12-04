"""Application boundary exceptions that API adapters map to HTTP responses."""


class FailClosedOperation(RuntimeError):
    """A required safety control rejected execution before or during a mutation."""


class SimulatorDatabaseUnavailable(FailClosedOperation):
    """SQLite failed while executing or reconciling a simulator operation."""


class ResourceResolutionError(ValueError):
    """A model supplied an unknown, ambiguous, or out-of-scope resource identifier."""

    def __init__(self, message: str, resolution: dict[str, object]) -> None:
        super().__init__(message)
        self.resolution = resolution


class EvidenceUnavailableError(RuntimeError):
    """A simulator evidence source is deliberately absent from the active fixture."""

    def __init__(self, source: str) -> None:
        super().__init__(f"{source} evidence is unavailable for this incident")
        self.source = source
