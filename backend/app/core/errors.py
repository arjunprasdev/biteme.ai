class ProviderError(Exception):
    """An upstream provider (Sarvam, Supabase Storage, push) failed. HTTP 502."""

    def __init__(self, service: str, message: str, *, retryable: bool = False):
        super().__init__(f"[{service}] {message}")
        self.service, self.message, self.retryable = service, message, retryable


class ValidationProblem(Exception):
    """Bad input. HTTP 422."""


class NotFound(Exception):
    """Resource missing or not owned by the caller. HTTP 404."""
