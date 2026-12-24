"""Turn exceptions into messages fit for the researcher's screen.

Database driver errors carry the full SQL statement and its parameters (paper text, embedding vectors).
Those belong in the worker log (logged with the traceback), not in the run's error shown in the UI.
"""

from sqlalchemy.exc import DBAPIError, SQLAlchemyError


def public_error(exc: BaseException, limit: int = 1000) -> str:
    if isinstance(exc, DBAPIError):
        orig = exc.orig if exc.orig is not None else exc
        detail = str(orig).strip().splitlines()[0] if str(orig).strip() else type(orig).__name__
        name = type(orig).__name__
        return f"Database error while saving results ({name}: {detail[:300]}). Details are in the worker log."
    if isinstance(exc, SQLAlchemyError):
        return f"Database error ({type(exc).__name__}). Details are in the worker log."
    return (str(exc) or type(exc).__name__)[:limit]
