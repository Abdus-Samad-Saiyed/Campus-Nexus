"""Campus-level middleware for cross-cutting concerns."""

import logging
import threading
from datetime import datetime, timezone as dt_timezone

from django.conf import settings

logger = logging.getLogger("django.request")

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


class GooglebotNotifyMiddleware:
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

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.method == "GET":
            self._maybe_notify(request)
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
