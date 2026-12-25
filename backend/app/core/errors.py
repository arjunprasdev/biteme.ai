class ProviderError(Exception):
    """Raised when a Sarvam (or other) provider call fails. Mapped to HTTP 502."""

    def __init__(self, service: str, message: str, *, retryable: bool = False):
        super().__init__(f"[{service}] {message}")
        self.service = service
        self.message = message
        self.retryable = retryable


class ValidationProblem(Exception):
    """Bad user input (empty audio, unsupported language...). Mapped to HTTP 422."""
