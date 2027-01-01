"""The { "data": ..., "error": ... } envelope used by every JSON endpoint."""

from fastapi.responses import JSONResponse


def ok(data) -> dict:
    return {"data": data, "error": None}


def fail(status: int, code: str, message: str, fields: dict | None = None) -> JSONResponse:
    error = {"code": code, "message": message}
    if fields:
        error["fields"] = fields
    return JSONResponse({"data": None, "error": error}, status_code=status)


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, fields: dict | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.fields = status, code, message, fields
