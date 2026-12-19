#!/usr/bin/env python

from functools import wraps
import logging

logger = logging.getLogger(__name__)


def try_multi(n_tries, exceptions):
    """
    Try the specified procedure up to N times.
    If it fails with a retryable exception, log it and keep trying.
    If all attempts are exhausted, log the failure and re-raise the exception.
    Any other exception is raised immediately, without a retry.

    Args:
        n_tries (int): Maximum number of attempts (must be >= 1).
        exceptions (type or tuple): Exception class or tuple of exception
            classes that are safe to retry, i.e. transient failures. Each must
            inherit from Exception, so BaseException subclasses such as
            KeyboardInterrupt and SystemExit are never caught or retried.
    """
    if isinstance(n_tries, bool) or not isinstance(n_tries, int) or n_tries < 1:
        raise ValueError(f"n_tries must be an integer of at least 1, got {n_tries!r}")

    retryable_exceptions = exceptions if isinstance(exceptions, tuple) else (exceptions,)
    if not retryable_exceptions or not all(
            isinstance(exc, type) and issubclass(exc, Exception) for exc in retryable_exceptions):
        raise TypeError(
            "exceptions must be an Exception subclass or a non-empty tuple of Exception "
            f"subclasses, got {exceptions!r}"
        )

    def try_multi_helper(fn):
        name = getattr(fn, "__qualname__", repr(fn))

        @wraps(fn)
        def retried_fn(*args, **kwargs):
            for attempt in range(1, n_tries + 1):
                try:
                    return fn(*args, **kwargs)
                except retryable_exceptions as e:
                    if attempt == n_tries:
                        # WARNING, not ERROR: the 'esp' logger mails admins at
                        # ERROR, and the caller still sees the exception.
                        logger.warning("All %d attempts for %s failed with %s: %s.",
                                       n_tries, name, type(e).__name__, e, exc_info=True)
                        raise
                    logger.warning("Attempt %d/%d for %s failed with %s: %s. Retrying...",
                                   attempt, n_tries, name, type(e).__name__, e)
        return retried_fn
    return try_multi_helper
