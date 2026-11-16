"""A retry decorator with a maximum depth and growing pauses between tries."""

import functools
import logging
import time
from collections.abc import Callable
from typing import Any

log = logging.getLogger("sovereign_hq.retry")


class RetryDepthExceeded(RuntimeError):
    """A function kept failing until the maximum depth was reached."""


def guarded_retry(
    max_depth: int,
    base_delay: float,
    retry_on: tuple[type[BaseException], ...],
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Retry the decorated function on the listed errors, at most `max_depth` tries in total.

    Each retry calls the wrapper again one level deeper (recursion), waiting
    base_delay, then 2 x base_delay, then 4 x base_delay ... (exponential backoff).
    Errors that are not listed in `retry_on` are never retried.
    """

    def decorate(func: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(func)
        def wrapper(*args: Any, _depth: int = 0, **kwargs: Any) -> Any:
            try:
                return func(*args, **kwargs)
            except retry_on as error:
                if _depth + 1 >= max_depth:
                    raise RetryDepthExceeded(
                        f"{func.__name__} failed {max_depth} times: {error}"
                    ) from error
                delay = base_delay * 2**_depth
                log.warning(
                    "Try %d of %d for %s failed (%s); next try in %.1f s",
                    _depth + 1,
                    max_depth,
                    func.__name__,
                    type(error).__name__,
                    delay,
                )
                time.sleep(delay)
                return wrapper(*args, _depth=_depth + 1, **kwargs)

        return wrapper

    return decorate
