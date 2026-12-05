"""Regression tests for log-audit remediation and ASGI middleware cancellation safety."""

import asyncio
import logging
import os
import tempfile
import threading
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

from asgiref.sync import iscoroutinefunction
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.handlers.asgi import ASGIHandler
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.module_loading import import_string

from accounts.client_logger import write_persistent_log
from accounts.consumers import FriendChatConsumer
from accounts.models import PlatformFeedback
from coordinate.consumers import RideChatConsumer

User = get_user_model()


class AsgiMiddlewareAsyncCapabilityTests(TestCase):
    """Ensure all configured middlewares support ASGI async execution without SyncToAsync->AsyncToSync loops."""

    databases = {'default', 'guest_demo'}

    def test_all_middlewares_are_sync_and_async_capable(self):
        for mw_path in settings.MIDDLEWARE:
            cls = import_string(mw_path)
            self.assertTrue(
                getattr(cls, 'sync_capable', False),
                f"{mw_path} must set sync_capable = True",
            )
            self.assertTrue(
                getattr(cls, 'async_capable', False),
                f"{mw_path} must set async_capable = True",
            )

        handler = ASGIHandler()
        self.assertTrue(iscoroutinefunction(handler._middleware_chain))

    def test_asgi_disconnect_during_sync_view_does_not_log_shielded_cancelled_error(self):
        """Client http.disconnect mid-request must not emit 'CancelledError exception in shielded future'."""
        handler = ASGIHandler()
        asyncio_logger = logging.getLogger('asyncio')
        captured_records = []

        class _CaptureHandler(logging.Handler):
            def emit(self, record):
                captured_records.append(record.getMessage())

        cap = _CaptureHandler()
        asyncio_logger.addHandler(cap)

        async def scenario():
            view_entered = threading.Event()
            release_view = threading.Event()

            def slow_sync_view(request):
                view_entered.set()
                release_view.wait(timeout=2.0)
                from django.http import HttpResponse
                return HttpResponse("ok")

            scope = {
                'type': 'http',
                'asgi': {'version': '3.0'},
                'http_version': '1.1',
                'method': 'GET',
                'scheme': 'http',
                'path': '/health/',
                'raw_path': b'/health/',
                'query_string': b'',
                'headers': [(b'host', b'testserver')],
                'client': ('127.0.0.1', 54321),
                'server': ('testserver', 80),
            }

            recv_queue = asyncio.Queue()
            await recv_queue.put({'type': 'http.request', 'body': b'', 'more_body': False})

            async def receive():
                return await recv_queue.get()

            async def send(message):
                pass

            with patch.object(handler, 'resolve_request', return_value=(slow_sync_view, (), {})):
                task = asyncio.create_task(handler(scope, receive, send))
                for _ in range(100):
                    if view_entered.is_set():
                        break
                    await asyncio.sleep(0.01)
                await recv_queue.put({'type': 'http.disconnect'})
                await task
                release_view.set()
                await asyncio.sleep(0.05)

        try:
            asyncio.run(scenario())
        finally:
            asyncio_logger.removeHandler(cap)

        shielded_errors = [m for m in captured_records if 'shielded future' in m]
        self.assertEqual(shielded_errors, [], f"Unexpected asyncio shielded future logs: {shielded_errors}")


class TestLoggingIsolationTests(SimpleTestCase):
    """Ensure automated test runs never append to persistent disk logs."""

    def test_test_settings_nullifies_file_handlers(self):
        self.assertTrue(getattr(settings, 'TESTING', False))
        self.assertEqual(settings.LOGGING['handlers']['error_file']['class'], 'logging.NullHandler')
        self.assertEqual(settings.LOGGING['handlers']['verbose_file']['class'], 'logging.NullHandler')

    def test_write_persistent_log_skips_when_testing(self):
        with patch('accounts.client_logger._get_persistent_file_logger') as mock_get_logger:
            write_persistent_log(
                protocol='http',
                raw_msg='[04/Dec/2026 12:00:00] HTTP GET /test 200 [0.01, 127.0.0.1, N.A., N.A.]',
                status_code=200,
                path='/test',
                method='GET',
            )
            mock_get_logger.assert_not_called()


class WebSocketDisconnectResilienceTests(SimpleTestCase):
    """Ensure WebSocket disconnect handlers absorb channel layer ConnectionError cleanly."""

    def test_ride_chat_disconnect_handles_redis_error(self):
        consumer = RideChatConsumer()
        consumer.ride_id = 1
        consumer.group_name = 'ride_1'
        consumer.user_group_name = 'user_1'
        consumer.channel_name = 'chan_1'
        consumer.user = MagicMock(is_authenticated=True, id=1, enrollment_number='2024BCSE001')
        consumer._has_joined_presence = True
        consumer._remove_presence = AsyncMock()
        consumer.channel_layer = MagicMock()
        consumer.channel_layer.group_send = AsyncMock(side_effect=ConnectionError("Connection closed by server."))
        consumer.channel_layer.group_discard = AsyncMock(side_effect=ConnectionError("Connection closed by server."))

        asyncio.run(consumer.disconnect(1006))

    def test_friend_chat_disconnect_handles_redis_error(self):
        consumer = FriendChatConsumer()
        consumer.group_name = 'direct_chat_1_2'
        consumer.user_group_name = 'user_1'
        consumer.channel_name = 'chan_1'
        consumer.user = MagicMock(id=1, enrollment_number='2024BCSE001')
        consumer._presence_incremented = True
        consumer._decr_user_connection = AsyncMock(return_value=0)
        consumer.channel_layer = MagicMock()
        consumer.channel_layer.group_send = AsyncMock(side_effect=ConnectionError("Connection closed by server."))
        consumer.channel_layer.group_discard = AsyncMock(side_effect=ConnectionError("Connection closed by server."))

        asyncio.run(consumer.disconnect(1006))


class ProtectedMediaAndGuestDemoSafetyTests(TestCase):
    """Verify public feedback attachment serving and guest_demo fallback safety."""

    databases = {'default', 'guest_demo'}

    def setUp(self):
        self.user = User.objects.create_user(
            username='2024BCSE555',
            enrollment_number='2024BCSE555',
            email='2024bcse555@nitsri.ac.in',
            password='Password123!',
            first_name='Media',
            last_name='Tester',
            verified=True,
        )
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

    def test_anonymous_can_fetch_public_feedback_attachment_but_not_private(self):
        with override_settings(MEDIA_ROOT=self.temp_dir.name):
            public_fb = PlatformFeedback.objects.create(
                user=self.user,
                title='Public Bug',
                description='Public screenshot',
                is_private=False,
                attachment=SimpleUploadedFile('pub_shot.png', b'\x89PNG\r\n\x1a\n', content_type='image/png'),
            )
            private_fb = PlatformFeedback.objects.create(
                user=self.user,
                title='Private Bug',
                description='Private screenshot',
                is_private=True,
                attachment=SimpleUploadedFile('priv_shot.png', b'\x89PNG\r\n\x1a\n', content_type='image/png'),
            )

            res_pub = self.client.get(public_fb.attachment.url)
            self.assertEqual(res_pub.status_code, 200)
            if hasattr(res_pub, 'streaming_content') and hasattr(res_pub, 'close'):
                res_pub.close()

            res_priv = self.client.get(private_fb.attachment.url)
            self.assertEqual(res_priv.status_code, 403)

            # Non-feedback protected media still requires login redirect for anonymous users
            profile_dir = os.path.join(self.temp_dir.name, 'profiles')
            os.makedirs(profile_dir, exist_ok=True)
            with open(os.path.join(profile_dir, 'test_avatar.png'), 'wb') as f:
                f.write(b'\x89PNG\r\n\x1a\n')
            res_profile = self.client.get('/media/profiles/test_avatar.png')
            self.assertEqual(res_profile.status_code, 302)

    def test_guest_demo_create_ride_handles_missing_demo_user_gracefully(self):
        self.client.get(reverse('enter_guest_demo'))
        dep = (timezone.now() + timedelta(days=2)).strftime('%Y-%m-%dT%H:%M')
        with patch('accounts.demo.ensure_guest_demo_user', return_value=None):
            res = self.client.post(
                reverse('create_ride'),
                {
                    'route': 'NIT_TO_AIRPORT',
                    'departure_time': dep,
                    'total_spots': 3,
                    'visibility': 'MIXED',
                },
            )
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Could not save demo ride right now')
