"""Application boundary exceptions that API adapters map to HTTP responses."""


class FailClosedOperation(RuntimeError):
    """A required safety control rejected execution before or during a mutation."""


class SimulatorDatabaseUnavailable(FailClosedOperation):
    """SQLite failed while executing or reconciling a simulator operation."""
