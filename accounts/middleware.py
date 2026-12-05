"""Middleware for single active concurrent session enforcement and request client identity logging."""

import time
from asgiref.sync import iscoroutinefunction, markcoroutinefunction, sync_to_async
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.deprecation import MiddlewareMixin
from accounts.two_factor import hash_otp


class SingleSessionMiddleware(MiddlewareMixin):
    """Ensure each account can only have one active session at a time.

    If the same account logs in from another device or browser, the previous session is terminated.
    """

    def process_request(self, request):
        if request.user.is_authenticated:
            if getattr(request.user, 'is_deleted', False) or not request.user.is_active:
                logout(request)
                if request.path_info.startswith('/api/'):
                    return JsonResponse({'status': 'error', 'error': 'Account inactive.', 'code': 'ACCOUNT_INACTIVE'}, status=401)
                messages.error(request, "This account has been closed.")
                return redirect('login')

            actual_key = request.session.session_key
            auth_header = request.headers.get('Authorization', '') or request.META.get('HTTP_AUTHORIZATION', '')
            if request.path_info.startswith('/api/') and auth_header:
                parts = auth_header.split()
                if len(parts) == 2 and parts[0].lower() in ('bearer', 'token'):
                    actual_key = parts[1].strip()

            if actual_key:
                is_valid = True
                active_keys = request.user.get_active_session_keys() if hasattr(request.user, 'get_active_session_keys') else []
                expected_key = getattr(request.user, 'current_session_key', '')
                if active_keys:
                    is_valid = request.user.is_session_valid(actual_key)
                elif expected_key:
                    actual_hash = hash_otp(actual_key)
                    is_valid = (actual_key in expected_key.split(',') or actual_hash in expected_key.split(','))

                if not is_valid:
                    logout(request)
                    if request.path_info.startswith('/api/'):
                        return JsonResponse({'status': 'error', 'error': 'Session invalidated.', 'code': 'SESSION_REVOKED'}, status=401)
                    messages.warning(
                        request,
                        "You have been logged out because your session on this platform was replaced or revoked."
                    )
                    redirect_url = reverse('login')
                    next_url = request.get_full_path()
                    if next_url and next_url != '/':
                        redirect_url += f'?next={next_url}'
                    return redirect(redirect_url)

        return None


class IdleSessionTimeoutMiddleware(MiddlewareMixin):
    """Terminate authenticated sessions after a period of inactivity (sliding window).

    Configured via settings.SESSION_IDLE_TIMEOUT (default 1800 seconds = 30 minutes).
    Throttles database session writes to at most once per 60 seconds to maintain high performance.
    """

    EXEMPT_PREFIXES = (
        '/static/',
        '/media/',
        '/favicon.ico',
        '/robots.txt',
    )

    def process_request(self, request):
        if getattr(request, 'user', None) and request.user.is_authenticated:
            path = request.path_info
            if not any(path.startswith(prefix) for prefix in self.EXEMPT_PREFIXES):
                is_app = (
                    request.session.get('is_downloaded_app') or
                    request.COOKIES.get('nexus_standalone_app') == '1' or
                    request.headers.get('X-Nexus-App') == '1'
                )
                if is_app:
                    idle_timeout = 14 * 86400  # 2 weeks for downloaded app on PC and Mobile
                else:
                    idle_timeout = getattr(settings, 'SESSION_IDLE_TIMEOUT', 14 * 86400)
                if idle_timeout and idle_timeout > 0:
                    now = time.time()
                    last_activity = request.session.get('last_activity')

                    if last_activity is not None:
                        try:
                            elapsed = now - float(last_activity)
                        except (ValueError, TypeError):
                            elapsed = 0

                        if elapsed > idle_timeout:
                            logout(request)
                            if idle_timeout == 14 * 86400:
                                timeout_label = "2 weeks"
                            elif idle_timeout >= 86400:
                                days = idle_timeout // 86400
                                timeout_label = f"{days} day{'s' if days != 1 else ''}"
                            elif idle_timeout >= 3600:
                                hours = idle_timeout // 3600
                                timeout_label = f"{hours} hour{'s' if hours != 1 else ''}"
                            else:
                                mins = max(1, idle_timeout // 60)
                                timeout_label = f"{mins} minute{'s' if mins != 1 else ''}"
                            timeout_msg = f"Your session has expired due to {timeout_label} of inactivity. Please sign in again."
                            if request.path_info.startswith('/api/'):
                                return JsonResponse(
                                    {
                                        'status': 'error',
                                        'error': 'Session expired due to inactivity. Please sign in again.',
                                        'code': 'SESSION_IDLE_TIMEOUT',
                                    },
                                    status=401,
                                )
                            if request.headers.get('HX-Request') == 'true':
                                messages.info(request, timeout_msg)
                                response = HttpResponse(status=200)
                                response['HX-Redirect'] = reverse('login')
                                return response

                            messages.info(request, timeout_msg)
                            return redirect('login')

                    # Throttle updating last_activity to avoid saving the session on every request
                    if last_activity is None or (now - float(last_activity)) > 60:
                        request.session['last_activity'] = now
                        request.session.set_expiry(idle_timeout)
                        request.session.modified = True
                        try:
                            from django.utils import timezone
                            from accounts.models import User
                            User.objects.filter(id=request.user.id).update(last_seen=timezone.now())
                        except Exception:
                            pass

        return None


class ClientIdentityLoggingMiddleware:
    """Extract authenticated client identity (enrollment, name, real IP, receival timestamp)
    and record it for ASGI / Daphne console completion logging.
    """

    sync_capable = True
    async_capable = True

    def __init__(self, get_response):
        self.get_response = get_response
        self.async_mode = iscoroutinefunction(self.get_response)
        if self.async_mode:
            markcoroutinefunction(self)

    def __call__(self, request):
        if self.async_mode:
            return self.__acall__(request)
        initial_user = getattr(request, 'user', None)
        received_at = time.time()
        # Pre-seed user identity before get_response so ASGI wrappers can inspect it immediately
        self._record_client_identity(request, initial_user, received_at, None)
        response = None
        try:
            response = self.get_response(request)
            return response
        finally:
            self._record_client_identity(request, getattr(request, 'user', None), received_at, response)

    async def __acall__(self, request):
        initial_user = getattr(request, 'user', None)
        received_at = time.time()
        await sync_to_async(self._record_client_identity, thread_sensitive=True)(
            request, initial_user, received_at, None
        )
        response = None
        try:
            response = await self.get_response(request)
            return response
        finally:
            await sync_to_async(self._record_client_identity, thread_sensitive=True)(
                request, getattr(request, 'user', None), received_at, response
            )

    def _record_client_identity(self, request, initial_user=None, received_at=None, response=None):
        try:
            # 1. Determine client connection key matching Daphne's details['client']
            client_key = None
            scope = getattr(request, 'scope', None)
            if scope and scope.get('client'):
                client_key = f"{scope['client'][0]}:{scope['client'][1]}"
            elif request.META.get('REMOTE_ADDR') and request.META.get('REMOTE_PORT'):
                client_key = f"{request.META['REMOTE_ADDR']}:{request.META['REMOTE_PORT']}"
            else:
                client_key = request.META.get('REMOTE_ADDR')

            # 2. Extract real IP securely from trusted proxy headers
            from accounts.throttling import get_client_ip, _is_trusted_proxy
            import ipaddress as _ipaddr
            remote_addr = (request.META.get('REMOTE_ADDR') or '127.0.0.1').strip()[:45]
            trusted_proxies = getattr(settings, 'TRUSTED_PROXY_IPS', ['127.0.0.1'])
            cf_ip = (request.META.get('HTTP_CF_CONNECTING_IP') or '').strip()[:45]
            real_ip = None
            if cf_ip and _is_trusted_proxy(remote_addr, trusted_proxies):
                try:
                    _ipaddr.ip_address(cf_ip)
                    real_ip = cf_ip
                except ValueError:
                    real_ip = None
            if not real_ip:
                real_ip = (get_client_ip(request) or '')[:45]

            # 3. Resolve user identity
            user = getattr(request, 'user', None)
            if (not user or not getattr(user, 'is_authenticated', False)) and initial_user and getattr(initial_user, 'is_authenticated', False):
                user = initial_user

            # If still not authenticated, check mobile Bearer token in Authorization header
            if (not user or not getattr(user, 'is_authenticated', False)) and request.META.get('HTTP_AUTHORIZATION'):
                auth_header = request.META['HTTP_AUTHORIZATION']
                parts = auth_header.split()
                if len(parts) == 2 and parts[0].lower() in ('bearer', 'token'):
                    token = parts[1].strip()
                    user = self._get_user_from_token(token)

            from accounts.demo import is_guest_demo
            in_guest_demo = (
                is_guest_demo(request)
                or (user and getattr(user, 'is_guest_demo', False))
                or (user and getattr(user, 'username', '') == 'GUEST_DEMO')
            )

            enrollment = "N.A."
            name = "N.A."
            user_type = "unregistered"
            if in_guest_demo:
                user_type = "guest"
            elif user and getattr(user, 'is_authenticated', False):
                enrollment = getattr(user, 'enrollment_number', '') or getattr(user, 'username', 'N.A.') or 'N.A.'
                full_name = user.get_full_name() if hasattr(user, 'get_full_name') else ''
                name = full_name.strip() or getattr(user, 'display_name', '') or getattr(user, 'username', '') or enrollment
                if not name:
                    name = "N.A."
                if getattr(user, 'verified', False) or getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
                    user_type = "verified"
                else:
                    user_type = "fastrack"
            else:
                user_type = "unregistered"

            from accounts.client_logger import (
                register_client_identity,
                update_or_record_client_request,
                resolve_client_display,
                is_action_logger_active,
                is_asgi_logger_active,
                get_request_color,
                colorize,
            )
            real_client = resolve_client_display(client_key, real_ip)
            session_key = getattr(getattr(request, 'session', None), 'session_key', None)
            register_client_identity(
                session_key=session_key,
                client_key=client_key,
                enrollment=enrollment,
                name=name,
                real_client=real_client,
                user_type=user_type,
            )

            # OTP limit status display for explicitly flagged auth flows
            otp_info = getattr(request, '_active_otp_info', None)

            update_or_record_client_request(
                client_key,
                enrollment=enrollment,
                name=name,
                real_client=real_client,
                received_at=received_at,
                path=request.path_info,
                user_type=user_type,
                otp_info=otp_info,
            )
            if scope is not None:
                scope['client_identity'] = {
                    'enrollment': enrollment,
                    'name': name,
                    'user_type': user_type,
                    'real_client': real_client,
                    'otp_info': otp_info,
                }

            # If Daphne's custom Command.log_action is NOT active, log directly as fallback
            if not is_action_logger_active() and not is_asgi_logger_active() and response is not None:
                import datetime, zoneinfo
                import logging
                ist_tz = zoneinfo.ZoneInfo("Asia/Kolkata")
                server_time = datetime.datetime.fromtimestamp(received_at or time.time(), tz=ist_tz).strftime("%d/%b/%Y %H:%M:%S")
                duration = time.time() - (received_at or time.time())
                status_code = getattr(response, 'status_code', 200)
                method = request.method
                path = request.get_full_path()
                otp_str = f" {otp_info}" if otp_info else ""
                msg = f"[{server_time}] HTTP {method} {path} {status_code} [{duration:.2f}, {real_client}, {enrollment}, {name}]{otp_str}"
                color = get_request_color(status=status_code, path=path, user_type=user_type)
                colored_msg = colorize(msg, color)
                logger_instance = logging.getLogger("django.channels.server")
                if status_code >= 500:
                    logger_instance.error(colored_msg)
                elif status_code >= 400:
                    logger_instance.warning(colored_msg)
                else:
                    logger_instance.info(colored_msg)
        except Exception:
            pass

    @staticmethod
    def _get_user_from_token(token_key):
        if not token_key:
            return None
        try:
            from django.contrib.sessions.models import Session
            from django.contrib.auth import get_user_model
            from django.utils import timezone
            from accounts.two_factor import hash_otp

            session = Session.objects.filter(session_key=token_key, expire_date__gt=timezone.now()).first()
            if not session:
                return None
            data = session.get_decoded()
            user_id = data.get('_auth_user_id')
            if not user_id:
                return None
            User = get_user_model()
            user = User.objects.filter(pk=user_id, is_active=True).first()
            if not user or getattr(user, 'is_deleted', False):
                return None
            token_hash = hash_otp(token_key)
            if hasattr(user, 'is_session_valid'):
                active_keys = user.get_active_session_keys()
                if active_keys and not user.is_session_valid(token_key):
                    return None
            elif user.current_session_key:
                active_keys = [k.strip() for k in user.current_session_key.split(',') if k.strip()]
                if active_keys and token_key not in active_keys and token_hash not in active_keys:
                    return None
            return user
        except Exception:
            return None


from django.middleware.security import SecurityMiddleware

class CampusSecurityMiddleware(SecurityMiddleware):
    """Enforce HTTPS redirect and HSTS for public domains while permitting local loopback.
    Automatically ensures CSRF and session cookies receive HttpOnly, Secure, and SameSite flags,
    and attaches Content-Security-Policy headers to all responses.
    """
    def process_request(self, request):
        host = request.get_host().split(':')[0].lower()
        if host in ('localhost', '127.0.0.1', '0.0.0.0', 'testserver') or host.startswith(('192.168.', '10.', '172.')):
            return None
        return super().process_request(request)

    def process_response(self, request, response):
        response = super().process_response(request, response)
        if 'Content-Security-Policy' not in response:
            response['Content-Security-Policy'] = (
                "default-src 'self' https: data: blob:; "
                "script-src 'self' 'unsafe-inline' 'unsafe-eval' https://cdn.jsdelivr.net; "
                "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
                "font-src 'self' data: https://fonts.gstatic.com https://cdn.jsdelivr.net; "
                "img-src 'self' data: blob: https:; "
                "connect-src 'self' wss: ws: https:; "
                "frame-ancestors 'none';"
            )
        if hasattr(response, 'cookies'):
            for name, morsel in response.cookies.items():
                if name.lower() in ('csrftoken', 'sessionid'):
                    morsel['httponly'] = True
                    morsel['samesite'] = 'Lax'
                    if request.is_secure():
                        morsel['secure'] = True
        return response
