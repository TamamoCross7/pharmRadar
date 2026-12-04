from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from src.models import CustomModel


class ErrorResponse(CustomModel):
    """Standardized API error payload."""

    error_code: str
    message: str


class AppException(Exception):
    """Base application domain exception mapped to HTTP responses."""

    def __init__(
        self,
        message: str,
        status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
        error_code: str = "INTERNAL_ERROR",
    ) -> None:
        self.message = message
        self.status_code = status_code
        self.error_code = error_code
        super().__init__(message)


class NotFoundException(AppException):
    """Raised when a requested domain resource does not exist."""

    def __init__(self, message: str = "Resource not found", error_code: str = "NOT_FOUND") -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_404_NOT_FOUND,
            error_code=error_code,
        )


class ConflictException(AppException):
    """Raised when an operation conflicts with existing resource state."""

    def __init__(self, message: str = "Resource conflict", error_code: str = "CONFLICT") -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_409_CONFLICT,
            error_code=error_code,
        )


class BadRequestException(AppException):
    """Raised when request input fails business-level validation."""

    def __init__(self, message: str = "Bad request", error_code: str = "BAD_REQUEST") -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code=error_code,
        )


def register_exception_handlers(app: FastAPI) -> None:
    """Register global exception handlers on the FastAPI application."""

    @app.exception_handler(AppException)
    async def _handle_app_exception(_request: Request, exc: AppException) -> JSONResponse:
        payload = ErrorResponse(error_code=exc.error_code, message=exc.message)
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())
