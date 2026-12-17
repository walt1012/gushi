"""统一重试装饰器，用于对网络请求进行指数退避重试。"""

import functools
import logging
import time
from collections.abc import Callable
from typing import ParamSpec, TypeVar

P = ParamSpec("P")
T = TypeVar("T")

logger = logging.getLogger(__name__)


def retry(
    max_attempts: int = 3,
    base_delay: float = 2.0,
    exceptions: tuple[type[BaseException], ...] = (Exception,),
) -> Callable[[Callable[P, T]], Callable[P, T]]:
    """对函数进行固定延迟重试。

    Args:
        max_attempts: 最大尝试次数（含首次）。
        base_delay: 每次重试之间的基础延迟（秒）。
        exceptions: 需要捕获并重试的异常类型元组。
    """

    def decorator(func: Callable[P, T]) -> Callable[P, T]:
        @functools.wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
            last_error: BaseException | None = None
            for attempt in range(1, max_attempts + 1):
                try:
                    return func(*args, **kwargs)
                except exceptions as exc:
                    last_error = exc
                    if attempt == max_attempts:
                        break
                    logger.warning(
                        "%s attempt %d/%d failed: %s; retrying in %.1fs",
                        func.__name__,
                        attempt,
                        max_attempts,
                        exc,
                        base_delay,
                    )
                    time.sleep(base_delay)
            assert last_error is not None
            raise last_error

        return wrapper

    return decorator
