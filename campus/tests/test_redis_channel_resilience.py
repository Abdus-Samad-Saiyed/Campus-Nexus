import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from channels.exceptions import StopConsumer
from channels.utils import await_many_dispatch
from channels_redis.core import RedisChannelLayer
from django.test import SimpleTestCase
from redis import exceptions as redis_exceptions

from campus.channel_layers import ResilientRedisChannelLayer, build_redis_channel_url


class RedisChannelResilienceTests(SimpleTestCase):
    """Regression suite for ResilientRedisChannelLayer timeout/disconnect handling."""

    def test_build_redis_channel_url_normalizes_params(self):
        url1 = build_redis_channel_url("redis://127.0.0.1:6379/0")
        self.assertIn("protocol=2", url1)
        self.assertIn("socket_timeout=15", url1)
        self.assertIn("socket_connect_timeout=5", url1)

        already = "redis://127.0.0.1:6379/0?protocol=2&socket_timeout=20"
        self.assertEqual(build_redis_channel_url(already), already)

    def test_create_pool_injects_keepalive_and_health_check(self):
        layer = ResilientRedisChannelLayer(hosts=["redis://127.0.0.1:6379/0"])
        pool = layer.create_pool(0)
        self.assertEqual(pool.connection_kwargs.get("health_check_interval"), 30)
        self.assertTrue(pool.connection_kwargs.get("socket_keepalive"))

    def test_transient_brpop_timeout_resets_socket_and_retries_cleanly(self):
        async def scenario():
            layer = ResilientRedisChannelLayer(hosts=["redis://127.0.0.1:6379/0"])
            loop = asyncio.get_running_loop()
            fake_conn = SimpleNamespace(aclose=AsyncMock())
            layer._layers[loop] = SimpleNamespace(_connections={0: fake_conn})

            calls = {"count": 0}

            async def fake_super_brpop(self_arg, index, channel, timeout):
                calls["count"] += 1
                if calls["count"] == 1:
                    raise redis_exceptions.TimeoutError("Timeout reading from 127.0.0.1:6379")
                return b"payload"

            with patch.object(RedisChannelLayer, "_brpop_with_clean", new=fake_super_brpop):
                with patch("campus.channel_layers.asyncio.sleep", new=AsyncMock()) as mock_sleep:
                    first = await layer._brpop_with_clean(0, "test_chan", 5)
                    self.assertIsNone(first)
                    mock_sleep.assert_awaited_once_with(0.25)
                    fake_conn.aclose.assert_awaited_once_with(close_connection_pool=True)
                    self.assertNotIn(0, layer._layers[loop]._connections)

                    second = await layer._brpop_with_clean(0, "test_chan", 5)
                    self.assertEqual(second, b"payload")

        asyncio.run(scenario())

    def test_disconnect_stop_consumer_does_not_leak_redis_timeout(self):
        async def scenario():
            layer = ResilientRedisChannelLayer(hosts=["redis://127.0.0.1:6379/0"])

            async def fake_super_brpop(self_arg, index, channel, timeout):
                raise redis_exceptions.TimeoutError("Timeout reading from 127.0.0.1:6379")

            async def fake_receive():
                await asyncio.sleep(0.01)
                return {"type": "websocket.disconnect", "code": 1000}

            async def fake_channel_receive():
                while True:
                    res = await layer._brpop_with_clean(0, "test_chan", 5)
                    if res is not None:
                        return res

            async def fake_dispatch(msg):
                if msg["type"] == "websocket.disconnect":
                    raise StopConsumer()

            with patch.object(RedisChannelLayer, "_brpop_with_clean", new=fake_super_brpop):
                with self.assertRaises(StopConsumer):
                    await await_many_dispatch([fake_receive, fake_channel_receive], fake_dispatch)

        asyncio.run(scenario())

    def test_clean_receive_backup_swallows_transient_redis_error(self):
        async def scenario():
            layer = ResilientRedisChannelLayer(hosts=["redis://127.0.0.1:6379/0"])
            loop = asyncio.get_running_loop()
            fake_conn = SimpleNamespace(aclose=AsyncMock())
            layer._layers[loop] = SimpleNamespace(_connections={0: fake_conn})

            async def fake_super_clean(self_arg, index, channel):
                raise redis_exceptions.ConnectionError("Connection closed by server.")

            with patch.object(RedisChannelLayer, "_clean_receive_backup", new=fake_super_clean):
                await layer._clean_receive_backup(0, "test_chan")
                fake_conn.aclose.assert_awaited_once_with(close_connection_pool=True)

        asyncio.run(scenario())
