"""Domain errors with messages safe for API responses and job events."""


class StudioError(Exception):
    """The operation could not be completed."""


class ValidationError(StudioError):
    """An input did not satisfy the operation's contract."""


class NotFoundError(StudioError):
    """The requested object does not exist."""


class ConflictError(StudioError):
    """The requested operation conflicts with current state."""
