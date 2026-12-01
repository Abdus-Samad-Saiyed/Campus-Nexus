"""
Resilient Redis Channel Layer for Django Channels WebSockets.

Prevents transient Redis socket read/connect timeouts or half-open sockets
(e.g. after Windows sleep/wake or brief broker stalls) from crashing active
WebSocket consumers or masking StopConsumer cancellations during disconnect.
"""

import asyncio
import logging
import time

from channels_redis.core import RedisChannelLayer
from channels_redis.utils import _close_redis, create_pool as _channels_create_pool
from redis import exceptions as redis_exceptions

logger = logging.getLogger(__name__)

_TRANSIENT_REDIS_ERRORS = (
    redis_exceptions.TimeoutError,
    redis_exceptions.ConnectionError,
    TimeoutError,
    OSError,
)


def build_redis_channel_url(raw_url: str) -> str:
    """Normalize a Redis URL with RESP2 protocol and bounded socket timeouts."""
    url = raw_url or "redis://127.0.0.1:6379/0"
    if "protocol=" not in url:
        delimiter = "&" if "?" in url else "?"
        url = f"{url}{delimiter}protocol=2"
    if "socket_timeout=" not in url:
        delimiter = "&" if "?" in url else "?"
        url = f"{url}{delimiter}socket_timeout=15&socket_connect_timeout=5"
    return url


class ResilientRedisChannelLayer(RedisChannelLayer):
    """
    RedisChannelLayer subclass that evicts stale/timed-out sockets and retries
    cleanly on transient Redis read timeouts while honoring consumer cancellation.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._last_timeout_log_at = 0.0
        self._consecutive_timeouts = {}

    def create_pool(self, index):
        host_cfg = self.hosts[index].copy()
        host_cfg.setdefault("health_check_interval", 30)
        host_cfg.setdefault("socket_keepalive", True)
        return _channels_create_pool(host_cfg)

    async def _reset_connection(self, index: int) -> None:
        loop = asyncio.get_running_loop()
        layer = self._layers.get(loop)
        if not layer:
            return
        conn = layer._connections.pop(index, None)
        if conn is not None:
            try:
                await _close_redis(conn)
            except Exception:
                pass

    def _throttled_warn(self, message: str, *args) -> None:
        now = time.monotonic()
        if (now - self._last_timeout_log_at) >= 60.0:
            self._last_timeout_log_at = now
            logger.warning(message, *args)

    async def _brpop_with_clean(self, index, channel, timeout):
        loop = asyncio.get_running_loop()
        key = (id(loop), index)
        try:
            result = await super()._brpop_with_clean(index, channel, timeout)
            self._consecutive_timeouts.pop(key, None)
            return result
        except asyncio.CancelledError:
            raise
        except _TRANSIENT_REDIS_ERRORS as exc:
            attempt = self._consecutive_timeouts.get(key, 0) + 1
            self._consecutive_timeouts[key] = attempt
            backoff = min(0.25 * attempt, 2.0)
            self._throttled_warn(
                "Transient Redis channel timeout/disconnect on index=%s (%s); resetting socket and retrying in %.2fs.",
                index,
                exc,
                backoff,
            )
            await self._reset_connection(index)
            await asyncio.sleep(backoff)
            return None

    async def _clean_receive_backup(self, index, channel):
        try:
            await super()._clean_receive_backup(index, channel)
        except asyncio.CancelledError:
            raise
        except _TRANSIENT_REDIS_ERRORS as exc:
            self._throttled_warn(
                "Transient Redis error cleaning backup queue for %s (%s); resetting socket.",
                channel,
                exc,
            )
            await self._reset_connection(index)
