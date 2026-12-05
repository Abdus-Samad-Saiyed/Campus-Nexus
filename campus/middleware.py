"""Campus-level middleware for cross-cutting concerns."""

import logging
import threading
from datetime import datetime, timezone as dt_timezone

from asgiref.sync import iscoroutinefunction, markcoroutinefunction, sync_to_async
from django.conf import settings
from django.utils.deprecation import MiddlewareMixin
from whitenoise.middleware import WhiteNoiseMiddleware

logger = logging.getLogger("django.request")


class CampusWhiteNoiseMiddleware(WhiteNoiseMiddleware):
    """Async-capable WhiteNoise wrapper preventing ASGI sync_to_async chain wrapping."""

    sync_capable = True
    async_capable = True

    def __init__(self, get_response=None, settings=settings):
        super().__init__(get_response=get_response, settings=settings)
        self.async_mode = iscoroutinefunction(self.get_response)
        if self.async_mode:
            markcoroutinefunction(self)

    def __call__(self, request):
        if self.async_mode:
            return self.__acall__(request)
        return super().__call__(request)

    async def __acall__(self, request):
        if self.autorefresh:
            static_file = await sync_to_async(self.find_file, thread_sensitive=False)(request.path_info)
        else:
            static_file = self.files.get(request.path_info)
        if static_file is not None:
            return await sync_to_async(self.serve, thread_sensitive=False)(static_file, request)
        return await self.get_response(request)

# Paths that are never interesting for Googlebot tracking
_SKIP_PREFIXES = (
    "/static/",
    "/media/",
    "/favicon",
    "/robots.txt",
    "/sitemap.xml",
    "/manifest.json",
    "/.well-known/",
    "/api/",
    "/ws/",
    "/otp/",
    "/admin/",
)


class GooglebotNotifyMiddleware(MiddlewareMixin):
    """Send a one-time email notification when Googlebot crawls the site.

    Rate-limited to one email per 24 hours using Django's cache framework,
    so the owner is not spammed on every single request.  Sends only on GET
    requests to non-static, non-utility URLs.

    Email is sent asynchronously in a background thread so it never delays
    the crawl response.
    """

    # Cache key and TTL (24 hours)
    CACHE_KEY = "googlebot_crawl_notified"
    COOLDOWN_SECONDS = 24 * 60 * 60  # 24 h

    def process_response(self, request, response):
        if request.method == "GET":
            self._maybe_notify(request)
        return response

    async def __acall__(self, request):
        response = await self.get_response(request)
        if request.method == "GET":
            ua = request.META.get("HTTP_USER_AGENT", "")
            if any(bot in ua for bot in ("Googlebot", "APIs-Google", "Google-InspectionTool", "bingbot", "BingPreview")):
                await sync_to_async(self._maybe_notify, thread_sensitive=True)(request)
        return response

    def _maybe_notify(self, request):
        path = request.path_info or "/"
        # Skip noisy infrastructure paths
        if any(path.startswith(p) for p in _SKIP_PREFIXES):
            return

        ua = request.META.get("HTTP_USER_AGENT", "")
        crawler_name = None
        if "Googlebot" in ua or "APIs-Google" in ua or "Google-InspectionTool" in ua:
            crawler_name = "Googlebot"
        elif "bingbot" in ua or "BingPreview" in ua:
            crawler_name = "Bingbot"
        if not crawler_name:
            return

        cache_key = self.CACHE_KEY if crawler_name == "Googlebot" else f"{self.CACHE_KEY}:{crawler_name.lower()}"
        # Rate-limit: only email once per 24 hours per search engine
        try:
            from django.core.cache import cache
            if cache.get(cache_key):
                return
            # Mark immediately to prevent race condition in multi-worker setup
            cache.set(cache_key, True, self.COOLDOWN_SECONDS)
        except Exception:
            return  # Cache unavailable — skip silently

        # Fire-and-forget email in a background thread
        thread = threading.Thread(
            target=self._send_notification,
            args=(crawler_name, path, ua, request.META.get("HTTP_CF_CONNECTING_IP") or request.META.get("REMOTE_ADDR", "unknown")),
            daemon=True,
        )
        thread.start()

    @staticmethod
    def _send_notification(crawler_name: str, path: str, user_agent: str, remote_ip: str):
        """Send the search-engine crawler notification email."""
        try:
            from django.core.mail import send_mail

            owner_email = getattr(settings, "SITE_OWNER_EMAIL", None)
            canonical_url = getattr(settings, "CANONICAL_SITE_URL", "https://dev.campus-nexus.online")
            if not owner_email:
                return

            timestamp = datetime.now(dt_timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
            subject = f"[Campus Nexus] {crawler_name} is crawling your site"
            message = (
                f"Campus Nexus — {crawler_name} Crawl Detected\n"
                f"{'=' * 60}\n\n"
                f"  Crawler   : {crawler_name}\n"
                f"  Timestamp : {timestamp}\n"
                f"  Path      : {canonical_url}{path}\n"
                f"  User-Agent: {user_agent}\n"
                f"  Source IP : {remote_ip}\n\n"
                f"{crawler_name} is actively indexing your site.\n\n"
                f"(Next email notification for {crawler_name}: 24 hours from now)\n"
            )

            send_mail(
                subject=subject,
                message=message,
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", None),
                recipient_list=[owner_email],
                fail_silently=True,
            )
            logger.info("[GooglebotNotify] Crawl email sent to %s for path %s", owner_email, path)
        except Exception as exc:
            logger.debug("[GooglebotNotify] Email failed: %s", exc)
