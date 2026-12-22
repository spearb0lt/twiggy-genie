"""One error type for every rule the commerce layer refuses to break."""

from typing import Any


class TwiggyError(Exception):
    """A refusal the caller can act on. `code` is stable; `message` is for people and models."""

    def __init__(self, code: str, message: str, status: int = 400, **details: Any):
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details

    def as_dict(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message, **self.details}}
