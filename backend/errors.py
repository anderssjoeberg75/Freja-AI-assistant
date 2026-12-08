"""Helpers that turn unexpected exceptions into safe HTTP errors.

Raw exception text can carry file paths, SQL, internal hosts or provider responses, so it is
logged on the server and the client only gets a generic message (CWE-209; issues #63, #64,
#67, #68, #72, #74, #79, #82-#84, #86, #87, #89, #98, #103-#105)."""

import logging

from fastapi import HTTPException

logger = logging.getLogger("freja.errors")

GENERIC_MESSAGES = {
    400: "The request could not be processed.",
    404: "Not found.",
    502: "The upstream service could not be reached.",
    503: "The service is temporarily unavailable.",
}


def internal_error(context: str, exc: BaseException, status_code: int = 500,
                   public_message: str | None = None) -> HTTPException:
    """Logs exc with context and returns an HTTPException with a generic detail.

    An HTTPException raised deliberately inside the try block is passed through unchanged, so
    a validation 400 is not turned into a 500 (#49)."""
    if isinstance(exc, HTTPException):
        return exc
    logger.error("%s failed: %s", context, exc, exc_info=exc)
    detail = public_message or GENERIC_MESSAGES.get(status_code, "An internal error occurred.")
    return HTTPException(status_code=status_code, detail=detail)
