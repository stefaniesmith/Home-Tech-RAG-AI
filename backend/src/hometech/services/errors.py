"""Sanitized application failures shared across HTTP, workers, and graph services."""


class ApplicationError(Exception):
    """Carry a public status/message without leaking underlying provider exceptions."""

    def __init__(self, status_code: int, detail: str) -> None:
        """Record the public failure status and explanation for boundary adapters."""
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail)
