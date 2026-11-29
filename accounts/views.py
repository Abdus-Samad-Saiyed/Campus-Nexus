"""Views for the accounts app.

URL summary:
  /                           → landing (public)
  /dashboard/                 → dashboard (@login_required)
  /profile/<enrollment>/      → profile view (@login_required)
  /apply/                     → application form (public, throttled)
  /apply/success/             → success page (public)
  /applications/              → superuser: list applications
  /applications/<id>/approve/ → superuser: approve application (POST only)
  /applications/<id>/reject/  → superuser: reject application (POST only)
  /analytics/                 → superuser: analytics dashboard
  /friends/<enrollment>/request/  → send friend request (POST only)
  /friends/<id>/accept/           → accept friend request (POST only)
"""

import json
import logging
import threading
import os
import sys
import time
import uuid
from functools import wraps
from datetime import timedelta
from PIL import Image

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login as auth_login, logout as auth_logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.hashers import make_password
from django.contrib.auth.password_validation import validate_password
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import IntegrityError, connections, transaction

logger = logging.getLogger(__name__)
from django.db.models import Case, Count, IntegerField, OuterRef, Q, Subquery, When
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.template.defaultfilters import date as date_filter
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt

from coordinate.models import RideParticipant, RideRequest

from .forms import AccountApplicationForm, EarlyLaunchDeclarationForm, EnrollmentAuthenticationForm
from .notifications import send_user_notification
from .models import (
    AccountApplication,
    Announcement,
    AnnouncementReceipt,
    AuditEvent,
    DirectMessage,
    DirectMessageReport,
    Friendship,
    FriendRequest,
    PasskeyCredential,
    PhoneOTP,
    PhysicalVerificationRequest,
    User,
    WebPushSubscription,
    log_audit_event,
)
from .throttling import rate_limit

def verified_student_required(view_func):
    """Decorator to ensure user is active, verified, and not soft-deleted."""
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('login')
        from accounts.demo import is_guest_demo
        if is_guest_demo(request):
            messages.error(request, "This area is restricted in Guest Demo Mode to protect student privacy.")
            return redirect('dashboard')
        from coordinate.policies import is_verified_student
        if request.user.is_staff or request.user.is_superuser or is_verified_student(request.user):
            return view_func(request, *args, **kwargs)
        messages.error(request, "Access restricted to verified students. Your account verification is pending.")
        return redirect('dashboard')
    return _wrapped

from .two_factor import (
    can_resend_otp,
    create_phone_otp,
    get_active_otp,
    emit_otp_console_log,
    generate_webauthn_challenge,
    verify_passkey_assertion,
    verify_passkey_registration,
    verify_phone_otp,
    normalize_phone_number,
)

from campus.services import get_all_services
from coordinate.policies import (
    can_view_profile_field,
    can_view_student_directory,
    is_verified_student,
)

# ---------------------------------------------------------------------------
# Access helpers
# ---------------------------------------------------------------------------

def _is_superuser(user):
    return user.is_active and user.is_superuser


# ---------------------------------------------------------------------------
# Public views
# ---------------------------------------------------------------------------

def _get_landing_context(request):
    """Context for the platform umbrella homepage, modular services, about, contributors, and contact."""
    from accounts.models import Contributor, PlatformFeedback
    services = [s for s in get_all_services() if s.get('is_active')]
    contributors = Contributor.objects.filter(is_active=True).select_related('nominated_by', 'user').order_by('created_at')
    can_manage_contributors = bool(request.user.is_authenticated and (request.user.is_superuser or request.user.is_staff))
    
    top_bug_hunters = list(
        PlatformFeedback.objects
        .exclude(submitter_name='')
        .values('submitter_name')
        .annotate(bugs=Count('id', filter=Q(feedback_type='BUG')), total=Count('id'))
        .filter(bugs__gt=0)
        .order_by('-bugs', '-total')[:4]
    )

    public_upcoming_rides = []
    try:
        from coordinate.models import RideRequest
        from django.utils import timezone
        now = timezone.now()
        rides_qs = (
            RideRequest.objects.filter(status='OPEN', departure_time__gte=now)
            .order_by('departure_time')[:3]
        )
        for r in rides_qs:
            public_upcoming_rides.append({
                'id': r.id,
                'from_location': r.from_location,
                'to_location': r.to_location,
                'departure_time': r.departure_time,
                'available_seats': r.available_seats,
                'total_spots': r.total_spots,
                'is_full': r.is_full,
            })
    except Exception:
        public_upcoming_rides = []

    return {
        'services': services,
        'contributors': contributors,
        'can_manage_contributors': can_manage_contributors,
        'top_bug_hunters': top_bug_hunters,
        'public_upcoming_rides': public_upcoming_rides,
    }


def landing(request):
    """Platform homepage presenting the Campus Nexus umbrella platform, dashboard cockpit (when authenticated), about, contributors, and contact desk."""
    context = _get_landing_context(request)
    if request.user.is_authenticated:
        context.update(_get_dashboard_context(request))
        return render(request, 'accounts/dashboard.html', context)
    return render(request, 'landing.html', context)


def service_catalogue(request):
    """Campus Nexus Service Directory accessible by all users."""
    services = get_all_services()
    return render(request, 'nexus/catalogue.html', {
        'services': services,
    })


def enforce_single_session_login(request, user: User):
    """
    Enforce multi-platform simultaneous login policy:
    1. One sign-in per platform at a time (concurrent login on same platform terminates prior session).
    2. Multiple sign-ins across different platforms allowed up to a maximum of 3.
    3. If a 4th platform logs in, the least-recently-active platform session is evicted.
    """
    from accounts.utils import enforce_platform_session_login
    return enforce_platform_session_login(request, user)


def _safe_redirect_url(request, redirect_to, fallback='dashboard'):
    """Ensure redirection target belongs to the current host and scheme."""
    if redirect_to and url_has_allowed_host_and_scheme(
        url=redirect_to,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect_to
    return fallback


def is_downloaded_app_request(request) -> bool:
    """Determine if request originates from installed/downloaded PWA app on PC or Mobile."""
    if request.COOKIES.get('nexus_standalone_app') == '1':
        return True
    if request.headers.get('X-Nexus-App') == '1':
        return True
    if request.GET.get('source') == 'pwa':
        return True
    if request.session.get('is_downloaded_app'):
        return True
    return False


def custom_csrf_failure(request, reason=""):
    """Redirect already-authenticated users on stale /login/ CSRF failures instead of showing 403."""
    if getattr(request, 'user', None) and request.user.is_authenticated and request.path == '/login/':
        return redirect('dashboard')
    from django.views.csrf import csrf_failure
    return csrf_failure(request, reason=reason)


@rate_limit(key_prefix='login', limit=10, period_seconds=60)
def custom_login_view(request, extra_context=None):
    """Enrollment-based authentication with single concurrent session & 2FA intercept.
    Compatible with Django admin login redirection (admin.site.login = custom_login_view).
    """
    if request.GET.get('reason') == 'inactivity':
        if request.user.is_authenticated:
            auth_logout(request)
        messages.info(request, "Your session has expired due to inactivity. Please sign in again.")
        return redirect('login')

    if request.user.is_authenticated:
        return redirect('dashboard')

    redirect_to = _safe_redirect_url(request, request.POST.get('next', request.GET.get('next', '')), fallback='')

    if request.method == 'POST':
        form = EnrollmentAuthenticationForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()

            # Synthetic branch debug accounts (20XX...) bypass 2FA only in debug/test/alpha environments
            if user.is_debug_account:
                auth_login(request, user)
                enforce_single_session_login(request, user)
                is_app = is_downloaded_app_request(request)
                if is_app:
                    request.session.set_expiry(14 * 86400)
                    request.session['is_downloaded_app'] = True
                else:
                    request.session['just_signed_in'] = True
                request.session['auth_timestamp'] = timezone.now().timestamp()
                log_audit_event(
                    event_type='LOGIN_SUCCESS',
                    actor_enrollment=user.enrollment_number,
                    description='Debug account signed in successfully (2FA bypassed)',
                )
                response = redirect(redirect_to or 'dashboard')
                if is_app:
                    response.set_cookie(
                        'nexus_app_remembered_user',
                        user.enrollment_number,
                        max_age=14 * 86400,
                        path='/',
                        samesite='Lax',
                        secure=request.is_secure(),
                    )
                return response

            # Real accounts: Staff, Superusers, or users with 2FA enabled require 2FA verification
            if user.two_factor_enabled or user.is_staff or user.is_superuser:
                request.session['pre_2fa_user_id'] = user.pk
                request.session['pre_2fa_redirect'] = redirect_to
                request.session['pre_2fa_time'] = timezone.now().timestamp()
                request.session.pop('pre_2fa_method', None)
                return redirect('two_factor_verify')

            auth_login(request, user)
            enforce_single_session_login(request, user)
            is_app = is_downloaded_app_request(request)
            if is_app:
                request.session.set_expiry(14 * 86400)
                request.session['is_downloaded_app'] = True
            else:
                request.session['just_signed_in'] = True

            request.session['auth_timestamp'] = timezone.now().timestamp()
            log_audit_event(
                event_type='LOGIN_SUCCESS',
                actor_enrollment=user.enrollment_number,
                description='Student signed in successfully (2-week app session: %s)' % is_app,
            )
            response = redirect(redirect_to or 'dashboard')
            if is_app:
                response.set_cookie(
                    'nexus_app_remembered_user',
                    user.enrollment_number,
                    max_age=14 * 86400,
                    path='/',
                    samesite='Lax',
                    secure=request.is_secure(),
                )
            return response
        else:
            login_username = request.POST.get('username', '').strip().upper()
            log_audit_event(
                event_type='LOGIN_FAILURE',
                actor_enrollment=login_username[:20],
                description='Failed login attempt',
            )
            if not getattr(settings, 'EARLY_LAUNCH_MODE', False):
                try:
                    from django.db import connections
                    from accounts.utils import is_test_environment
                    if not is_test_environment() and 'temp_early_access' in connections:
                        from accounts.models import User as UserModel
                        if UserModel.objects.using('temp_early_access').filter(enrollment_number=login_username).exists():
                            messages.info(
                                request,
                                "Notice: This account was registered during the temporary Early Launch period. Early Launch Mode is currently closed. To access Campus Nexus for regular semester services, please submit a verified student application."
                            )
                except Exception:
                    pass
    else:
        form = EnrollmentAuthenticationForm(request)

    is_app = is_downloaded_app_request(request)
    remembered_enrollment = request.COOKIES.get('nexus_app_remembered_user', '')
    remembered_user = None
    has_app_passkey = False
    if remembered_enrollment:
        remembered_user = User.objects.filter(
            enrollment_number=remembered_enrollment.strip().upper(),
            is_active=True,
        ).first()
        if remembered_user:
            has_app_passkey = PasskeyCredential.objects.filter(user=remembered_user).exists()

    context = {
        'form': form,
        'next': redirect_to,
        'is_downloaded_app': is_app,
        'remembered_user': remembered_user,
        'has_app_passkey': has_app_passkey,
    }
    if extra_context:
        context.update(extra_context)

    return render(request, 'registration/login.html', context)


@rate_limit(key_prefix='two_factor_verify', limit=10, period_seconds=60)
def two_factor_verify(request):
    """Handle 2FA verification: method choice (Passkey vs OTP), OTP dispatch, and verification."""
    user_id = request.session.get('pre_2fa_user_id')
    pre_2fa_time = request.session.get('pre_2fa_time')
    now_ts = timezone.now().timestamp()

    # Expire pre-2FA session state after 5 minutes (300 seconds)
    if not user_id or not pre_2fa_time or (now_ts - pre_2fa_time) > 300:
        request.session.pop('pre_2fa_user_id', None)
        request.session.pop('pre_2fa_redirect', None)
        request.session.pop('pre_2fa_time', None)
        request.session.pop('pre_2fa_method', None)
        messages.error(request, "Authentication session expired. Please sign in again.")
        return redirect('login')

    user = get_object_or_404(User, id=user_id)
    if not user.is_active or getattr(user, 'is_deleted', False):
        request.session.pop('pre_2fa_user_id', None)
        request.session.pop('pre_2fa_redirect', None)
        request.session.pop('pre_2fa_time', None)
        request.session.pop('pre_2fa_method', None)
        messages.error(request, "This account is inactive or disabled.")
        return redirect('login')
    redirect_to = _safe_redirect_url(request, request.session.get('pre_2fa_redirect', 'dashboard'))

    p = user.phone_number or ''
    masked_phone = f"{p[:3]} {'*' * max(0, len(p) - 6)} {p[-3:]}" if len(p) >= 6 else p
    e = user.email or ''
    masked_email = f"{e[:2]}***@{e.split('@')[1]}" if '@' in e else e

    registered_passkeys = list(
        PasskeyCredential.objects.filter(user=user)
        .values('credential_id', 'name')
    )

    # Allow switching back to the method selection screen
    if request.GET.get('method') == 'choose':
        request.session.pop('pre_2fa_method', None)
        return redirect('two_factor_verify')

    # Allow direct link to OTP screen if explicitly requested
    if request.GET.get('method') == 'otp':
        request.session['pre_2fa_method'] = 'otp'

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'send_otp' or action == 'choose_otp':
            can_resend, wait_seconds = can_resend_otp(user, purpose='2FA')
            if can_resend:
                otp, raw_code = create_phone_otp(user, purpose='2FA')
                if not getattr(otp, 'any_delivered', True):
                    messages.warning(request, "Carrier/SMTP delivery unavailable. If in server console fallback mode, enter the active verification code shown in the server console, or use a passkey.")
                elif getattr(otp, 'email_sent', False) and not getattr(otp, 'sms_sent', False):
                    messages.info(request, f"A 6-digit verification code has been dispatched to your email ({masked_email}). (SMS delivery is currently unavailable).")
                else:
                    messages.info(request, "A 6-digit verification code has been dispatched to your email and phone.")
            else:
                active_otp = get_active_otp(user, purpose='2FA')
                if active_otp:
                    request._active_otp_info = f"[OTP: {active_otp} (Cooldown: {wait_seconds}s)]"
                    emit_otp_console_log(active_otp, user, purpose='2FA', reason=f"Resend limit reached (wait {wait_seconds}s)", wait_seconds=wait_seconds)
                messages.info(request, f"A verification code was already dispatched recently. Please check your inbox or wait {wait_seconds} seconds before requesting a new code.")
            request.session['pre_2fa_method'] = 'otp'
            return redirect('two_factor_verify')

        elif action == 'resend':
            can_resend, wait_seconds = can_resend_otp(user, purpose='2FA')
            if can_resend:
                otp, raw_code = create_phone_otp(user, purpose='2FA')
                if not getattr(otp, 'any_delivered', True):
                    messages.warning(request, "Carrier/SMTP delivery unavailable. If in server console fallback mode, enter the active verification code shown in the server console, or use a passkey.")
                elif getattr(otp, 'email_sent', False) and not getattr(otp, 'sms_sent', False):
                    messages.info(request, f"A new 6-digit verification code has been dispatched to your email ({masked_email}). (SMS delivery is currently unavailable).")
                else:
                    messages.info(request, "A new 6-digit verification code has been dispatched to your email and phone.")
            else:
                active_otp = get_active_otp(user, purpose='2FA')
                if active_otp:
                    request._active_otp_info = f"[OTP: {active_otp} (Cooldown: {wait_seconds}s)]"
                    emit_otp_console_log(active_otp, user, purpose='2FA', reason=f"Resend limit reached (wait {wait_seconds}s)", wait_seconds=wait_seconds)
                messages.warning(request, f"Please wait {wait_seconds} seconds before requesting a new code.")
            request.session['pre_2fa_method'] = 'otp'
            return redirect('two_factor_verify')

        elif action == 'verify':
            otp_code = request.POST.get('otp_code', '').strip()
            success, msg = verify_phone_otp(user, submitted_code=otp_code, purpose='2FA')
            if success:
                request.session.pop('pre_2fa_user_id', None)
                request.session.pop('pre_2fa_redirect', None)
                request.session.pop('pre_2fa_time', None)
                request.session.pop('pre_2fa_method', None)

                auth_login(request, user, backend='django.contrib.auth.backends.ModelBackend')
                enforce_single_session_login(request, user)
                is_app = is_downloaded_app_request(request)
                if is_app:
                    request.session.set_expiry(14 * 86400)
                    request.session['is_downloaded_app'] = True
                else:
                    request.session['just_signed_in'] = True

                request.session['auth_timestamp'] = timezone.now().timestamp()
                request.session['security_otp_verified_until'] = (timezone.now() + timedelta(minutes=15)).isoformat()
                log_audit_event(
                    event_type='LOGIN_SUCCESS',
                    actor_enrollment=user.enrollment_number,
                    description='2FA OTP successfully verified via email/SMS (2-week app session: %s)' % is_app,
                )
                messages.success(request, f"Identity verified. Welcome back, {user.display_name}!")
                response = redirect(redirect_to or 'dashboard')
                if is_app:
                    response.set_cookie(
                        'nexus_app_remembered_user',
                        user.enrollment_number,
                        max_age=14 * 86400,
                        path='/',
                        samesite='Lax',
                        secure=request.is_secure(),
                    )
                return response
            else:
                request.session['pre_2fa_method'] = 'otp'
                messages.error(request, msg)

    # Render intermediate choice screen unless user explicitly chose OTP
    is_otp_screen = (request.session.get('pre_2fa_method') == 'otp')

    return render(request, 'registration/two_factor.html', {
        'masked_phone': masked_phone,
        'masked_email': masked_email,
        'user_obj': user,
        'registered_passkeys': registered_passkeys,
        'has_passkeys': len(registered_passkeys) > 0,
        'is_otp_screen': is_otp_screen,
    })


def _is_trusted_webauthn_host(host: str, request) -> bool:
    """Validate host candidate against request host, ALLOWED_HOSTS, configured origins, or known tunnel domains."""
    if not host:
        return False
    h = host.lower().strip()
    req_host = (request.get_host() or '').split(':')[0].lower()
    if h == req_host or h in ('localhost', '127.0.0.1', 'testserver'):
        return True
    if h.endswith('.trycloudflare.com'):
        return True
    for ah in getattr(settings, 'ALLOWED_HOSTS', []):
        ah_clean = str(ah).strip().lower()
        if ah_clean == '*':
            continue
        if ah_clean.startswith('.') and (h == ah_clean[1:] or h.endswith(ah_clean)):
            return True
        if h == ah_clean.split(':')[0]:
            return True
    from urllib.parse import urlparse
    for allowed_orig in getattr(settings, 'WEBAUTHN_ALLOWED_ORIGINS', []):
        p = urlparse(allowed_orig)
        if p.hostname and p.hostname.lower() == h:
            return True
    return False


def _get_webauthn_origin_and_rp_id(request):
    """
    Extract the effective WebAuthn origin, server expected rp_id, and client rp_id from request.
    Validates untrusted Origin/X-Forwarded-Host headers against allowed hosts & configured origins.
    """
    from urllib.parse import urlparse
    origin_header = request.headers.get('origin') or request.META.get('HTTP_ORIGIN')
    forwarded_host = request.META.get('HTTP_X_FORWARDED_HOST')
    forwarded_proto = request.META.get('HTTP_X_FORWARDED_PROTO')

    canonical_proto = 'https' if request.is_secure() else 'http'
    canonical_host = request.get_host()
    effective_origin = f"{canonical_proto}://{canonical_host}"

    if origin_header:
        candidate = origin_header.rstrip('/')
        parsed_cand = urlparse(candidate)
        if candidate in getattr(settings, 'WEBAUTHN_ALLOWED_ORIGINS', []) or (
            parsed_cand.scheme in ('https', 'http') and _is_trusted_webauthn_host(parsed_cand.hostname, request)
        ):
            effective_origin = candidate
    elif forwarded_host and _is_trusted_webauthn_host(forwarded_host.split(':')[0], request):
        proto = forwarded_proto if forwarded_proto in ('http', 'https') else canonical_proto
        effective_origin = f"{proto}://{forwarded_host}"

    # 2. Extract domain/host without port
    parsed = urlparse(effective_origin) if effective_origin else None
    host_candidate = parsed.hostname if (parsed and parsed.hostname) else canonical_host.split(':')[0]

    # WebAuthn rp.id cannot be an IP address (RFC 6265 / WebAuthn Level 2)
    import ipaddress
    try:
        ipaddress.ip_address(host_candidate)
        client_rp_id = None
        server_rp_id = host_candidate
    except ValueError:
        client_rp_id = host_candidate
        server_rp_id = host_candidate

    return effective_origin, server_rp_id, client_rp_id


def _get_webauthn_rp_id(request):
    """Return a valid domain string for WebAuthn rp.id or None if host is an IP address."""
    _, _, client_rp_id = _get_webauthn_origin_and_rp_id(request)
    return client_rp_id


@rate_limit(key_prefix='passkey_auth_chal', limit=10, period_seconds=60, methods=('GET', 'POST'))
def passkey_auth_challenge(request):
    """Generate WebAuthn challenge for bypassing 2FA or direct 1-touch passkey sign-in on downloaded app."""
    user_id = request.session.get('pre_2fa_user_id') or (request.user.pk if request.user.is_authenticated else None)
    now_ts = timezone.now().timestamp()

    # Validate pre_2fa session freshness if present
    if request.session.get('pre_2fa_user_id'):
        pre_2fa_time = request.session.get('pre_2fa_time')
        if not pre_2fa_time or (now_ts - pre_2fa_time) > 300:
            return JsonResponse({'error': 'Authentication session expired. Please sign in again.'}, status=401)

    # Direct passkey login on downloaded app: resolve strictly via trusted remembered cookie (isolated from pre_2fa_user_id)
    if not user_id:
        cookie_enrollment = request.COOKIES.get('nexus_app_remembered_user', '').strip().upper()
        req_enrollment = request.GET.get('enrollment_number', '').strip().upper()
        if not req_enrollment and request.body:
            try:
                body_data = json.loads(request.body.decode('utf-8'))
                req_enrollment = str(body_data.get('enrollment_number', '')).strip().upper()
            except Exception:
                pass

        # Prevent arbitrary user enumeration: require matching remembered device cookie for unauthenticated challenge lookup
        target_enrollment = ''
        if cookie_enrollment and (not req_enrollment or req_enrollment == cookie_enrollment):
            target_enrollment = cookie_enrollment

        if target_enrollment:
            target_user = User.objects.filter(
                enrollment_number=target_enrollment,
                is_active=True,
                is_deleted=False,
            ).first()
            if target_user and PasskeyCredential.objects.filter(user=target_user).exists():
                user_id = target_user.pk
                request.session['passkey_direct_login_user_id'] = target_user.pk
                request.session['passkey_direct_login_time'] = now_ts
                request.session['is_downloaded_app'] = is_downloaded_app_request(request)

    if not user_id:
        return JsonResponse({'error': 'No authentication session in progress.'}, status=401)

    user = get_object_or_404(User, id=user_id)
    challenge = generate_webauthn_challenge()
    request.session['passkey_challenge'] = challenge
    request.session['passkey_challenge_time'] = now_ts

    credentials = list(
        PasskeyCredential.objects.filter(user=user)
        .values_list('credential_id', flat=True)
    )

    return JsonResponse({
        'challenge': challenge,
        'credential_ids': credentials,
        'rp_id': _get_webauthn_rp_id(request),
    })


@rate_limit(key_prefix='passkey_auth_ver', limit=10, period_seconds=60)
@require_POST
def passkey_auth_verify(request):
    """Verify WebAuthn client assertion and bypass 2FA upon biometric / Windows Hello match."""
    now_ts = timezone.now().timestamp()
    pre_2fa_user_id = request.session.get('pre_2fa_user_id')
    direct_user_id = request.session.get('passkey_direct_login_user_id')

    if pre_2fa_user_id:
        user_id = pre_2fa_user_id
        session_time = request.session.get('pre_2fa_time')
    elif direct_user_id:
        user_id = direct_user_id
        session_time = request.session.get('passkey_direct_login_time')
    else:
        user_id = None
        session_time = None

    if not user_id or not session_time or (now_ts - session_time) > 300:
        return JsonResponse({'success': False, 'error': 'Session expired. Please sign in again.'}, status=401)

    user = get_object_or_404(User, id=user_id)
    if not user.is_active or getattr(user, 'is_deleted', False):
        request.session.pop('pre_2fa_user_id', None)
        request.session.pop('pre_2fa_redirect', None)
        request.session.pop('pre_2fa_time', None)
        request.session.pop('passkey_direct_login_user_id', None)
        request.session.pop('passkey_direct_login_time', None)
        return JsonResponse({'success': False, 'error': 'Account is inactive or disabled.'}, status=403)
    redirect_to = _safe_redirect_url(request, request.session.get('pre_2fa_redirect', '/dashboard/'), fallback='/dashboard/')
    challenge = request.session.pop('passkey_challenge', '')
    challenge_time = request.session.pop('passkey_challenge_time', None)
    if not challenge or not challenge_time or (now_ts - challenge_time) > 120:
        return JsonResponse({'success': False, 'error': 'Challenge already consumed, expired, or missing. Please try again.'}, status=400)

    try:
        data = json.loads(request.body.decode('utf-8'))
        credential_id = data.get('credential_id') or data.get('id', '')
        client_data_json = data.get('client_data_json') or data.get('response', {}).get('clientDataJSON', '')
        effective_origin, server_rp_id, _ = _get_webauthn_origin_and_rp_id(request)

        full_cred = data if ('response' in data and 'authenticatorData' in data['response']) else None

        success, msg = verify_passkey_assertion(
            user=user,
            credential_id=credential_id,
            client_data_json_b64=client_data_json,
            session_challenge=challenge,
            full_credential=full_cred,
            expected_rp_id=server_rp_id,
            expected_origin=effective_origin,
        )
        if success:
            request.session.pop('pre_2fa_user_id', None)
            request.session.pop('pre_2fa_redirect', None)
            request.session.pop('pre_2fa_time', None)
            request.session.pop('pre_2fa_method', None)
            request.session.pop('passkey_direct_login_user_id', None)
            request.session.pop('passkey_direct_login_time', None)

            auth_login(request, user, backend='django.contrib.auth.backends.ModelBackend')
            enforce_single_session_login(request, user)

            is_app = is_downloaded_app_request(request) or request.session.get('is_downloaded_app')
            if is_app:
                request.session.set_expiry(14 * 86400)
                request.session['is_downloaded_app'] = True
            else:
                request.session['just_signed_in'] = True

            request.session['auth_timestamp'] = timezone.now().timestamp()
            request.session['security_otp_verified_until'] = (timezone.now() + timedelta(minutes=30)).isoformat()
            try:
                request.session.save()
            except Exception:
                pass
            log_audit_event(
                event_type='LOGIN_SUCCESS',
                actor_enrollment=user.enrollment_number,
                description='Signed in via Windows Hello / Biometric Passkey (2-week app session: %s)' % is_app,
            )
            response = JsonResponse({'success': True, 'redirect_url': redirect_to or '/dashboard/'})
            if is_app:
                response.set_cookie(
                    'nexus_app_remembered_user',
                    user.enrollment_number,
                    max_age=14 * 86400,
                    path='/',
                    samesite='Lax',
                    secure=request.is_secure(),
                )
            return response
        else:
            return JsonResponse({'success': False, 'error': msg}, status=400)
    except Exception as exc:
        logger.warning("Passkey assertion error: %s", type(exc).__name__)
        return JsonResponse({'success': False, 'error': 'Invalid passkey assertion request.'}, status=400)


@login_required
@rate_limit(key_prefix='passkey_reg_chal', limit=10, period_seconds=60)
def passkey_reg_challenge(request):
    """Generate registration challenge for saving a biometric / Windows Hello key. Requires recent reauthentication."""
    from accounts.demo import is_guest_demo
    if is_guest_demo(request):
        return JsonResponse({'success': False, 'error': 'Restricted in Guest Demo Mode.'}, status=403)
    from accounts.utils import is_passkey_step_up_active
    if not is_passkey_step_up_active(request):
        return JsonResponse({
            'success': False,
            'error': 'Recent re-authentication required to register passkeys. Please verify your identity first.',
            'requires_step_up': True,
        }, status=403)

    challenge = generate_webauthn_challenge()
    request.session['passkey_reg_challenge'] = challenge
    request.session['passkey_reg_challenge_time'] = timezone.now().timestamp()
    try:
        request.session.save()
    except Exception:
        pass

    existing_creds = list(
        PasskeyCredential.objects.filter(user=request.user)
        .values_list('credential_id', flat=True)
    )

    return JsonResponse({
        'challenge': challenge,
        'user_id': str(request.user.pk),
        'user_name': request.user.enrollment_number,
        'display_name': request.user.display_name,
        'rp_id': _get_webauthn_rp_id(request),
        'exclude_credentials': existing_creds,
    })


def get_device_of_origin_from_ua(user_agent: str) -> str:
    """Extract human-readable device of origin and browser from User-Agent string."""
    if not user_agent:
        return "Biometric Key"
    ua = user_agent
    if "Windows" in ua:
        device = "Windows PC"
    elif "iPhone" in ua:
        device = "iPhone"
    elif "iPad" in ua:
        device = "iPad"
    elif "Macintosh" in ua or "Mac OS" in ua:
        device = "Mac"
    elif "Android" in ua:
        device = "Android"
    elif "Linux" in ua:
        device = "Linux"
    elif "CrOS" in ua:
        device = "Chromebook"
    else:
        device = "Biometric Key"

    if "Edg/" in ua:
        browser = "Edge"
    elif "Chrome/" in ua and "Edg/" not in ua:
        browser = "Chrome"
    elif "Safari/" in ua and "Chrome/" not in ua:
        browser = "Safari"
    elif "Firefox/" in ua:
        browser = "Firefox"
    elif "Opera" in ua or "OPR/" in ua:
        browser = "Opera"
    else:
        browser = ""

    return f"{device} ({browser})" if browser else device

@login_required
@rate_limit(key_prefix='passkey_reg_ver', limit=10, period_seconds=60)
@require_POST
def passkey_reg_verify(request):
    """Register and store new PasskeyCredential for the authenticated student. Requires recent reauthentication."""
    from accounts.demo import is_guest_demo
    if is_guest_demo(request):
        return JsonResponse({'success': False, 'error': 'Restricted in Guest Demo Mode.'}, status=403)
    from accounts.utils import is_passkey_step_up_active
    if not is_passkey_step_up_active(request):
        return JsonResponse({
            'success': False,
            'error': 'Recent re-authentication required to register passkeys.',
            'requires_step_up': True,
        }, status=403)

    now_ts = timezone.now().timestamp()
    challenge = request.session.pop('passkey_reg_challenge', '')
    challenge_time = request.session.pop('passkey_reg_challenge_time', None)

    if not challenge or not challenge_time or (now_ts - challenge_time) > 120:
        return JsonResponse({'success': False, 'error': 'Registration challenge expired, consumed, or missing.'}, status=400)

    try:
        data = json.loads(request.body.decode('utf-8'))

        # Label biometric keys by device of origin and time
        device_origin = data.get('device') or data.get('device_name')
        ua_header = request.META.get('HTTP_USER_AGENT', '')
        if not device_origin or device_origin in [
            'Windows Hello / Biometric Key',
            'Windows Hello / Biometric Passkey',
            'Windows Hello Device',
            'Biometric Key',
            'Passkey',
        ]:
            device_origin = get_device_of_origin_from_ua(ua_header)

        client_time = data.get('client_time')
        if not client_time:
            now = timezone.localtime(timezone.now())
            client_time = now.strftime("%b %d, %Y, %I:%M %p")

        raw_name = data.get('name', '').strip()
        default_placeholders = [
            'Windows Hello / Biometric Key',
            'Windows Hello / Biometric Passkey',
            'Windows Hello Device',
            'Passkey',
            'Biometric Key',
        ]
        if raw_name and raw_name not in default_placeholders and not raw_name.startswith('Passkey —'):
            if "—" in raw_name or "•" in raw_name:
                key_name = raw_name
            else:
                key_name = f"{raw_name} — {client_time}"
        elif "Windows" in ua_header:
            key_name = f"Windows Hello — {device_origin} • {client_time}"
        elif "Android" in ua_header or "CrOS" in ua_header:
            key_name = f"Google Password Manager — {device_origin} • {client_time}"
        elif "iPhone" in ua_header or "iPad" in ua_header or ("Mac" in ua_header and "Safari/" in ua_header and "Chrome/" not in ua_header):
            key_name = f"iCloud Keychain — {device_origin} • {client_time}"
        elif "Chrome/" in ua_header and "Edg/" not in ua_header:
            key_name = f"Google Password Manager — {device_origin} • {client_time}"
        else:
            key_name = f"{device_origin} — {client_time}"

        base_name = key_name[:95]
        counter = 1
        key_name = base_name
        while PasskeyCredential.objects.filter(user=request.user, name=key_name).exists():
            key_name = f"{base_name} ({counter})"
            counter += 1

        effective_origin, server_rp_id, _ = _get_webauthn_origin_and_rp_id(request)

        success, msg, cred_info = verify_passkey_registration(
            data=data,
            session_challenge=challenge,
            expected_rp_id=server_rp_id,
            expected_origin=effective_origin,
        )

        if not success:
            return JsonResponse({'success': False, 'error': msg}, status=400)

        if PasskeyCredential.objects.filter(credential_id=cred_info['credential_id']).exclude(user=request.user).exists():
            return JsonResponse({'success': False, 'error': 'Unable to register this passkey.'}, status=400)

        PasskeyCredential.objects.update_or_create(
            user=request.user,
            credential_id=cred_info['credential_id'],
            defaults={
                'public_key': cred_info['public_key'],
                'sign_count': cred_info.get('sign_count', 0),
                'name': key_name[:100],
            }
        )

        request.user.two_factor_enabled = True
        request.user.save(update_fields=['two_factor_enabled'])

        log_audit_event(
            event_type='PASSKEY_REGISTERED',
            actor_enrollment=request.user.enrollment_number,
            description=f'Registered passkey credential: {key_name[:50]}',
        )

        return JsonResponse({'success': True, 'message': 'Passkey registered successfully!'})
    except Exception as exc:
        return JsonResponse({'success': False, 'error': 'Passkey registration error.'}, status=400)


@login_required
@rate_limit(key_prefix='ver_sec_otp', limit=10, period_seconds=60)
@require_POST
def verify_security_otp(request):
    """Validate submitted phone/email OTP inline to activate 30-minute session grace window without full page submission."""
    from accounts.throttling import get_client_ip
    from django.core.cache import cache

    if getattr(request.user, 'is_debug_account', False):
        request.session['security_otp_verified_until'] = (timezone.now() + timedelta(minutes=30)).isoformat()
        try:
            request.session.save()
        except Exception:
            pass
        return JsonResponse({'success': True, 'message': 'Debug account verified.'})

    try:
        data = json.loads(request.body.decode('utf-8'))
        code = data.get('otp_code', '').strip()
    except Exception:
        code = request.POST.get('otp_code', '').strip()

    if not code:
        return JsonResponse({'success': False, 'error': 'Please enter the 6-digit verification code.'}, status=400)

    ok, msg = verify_phone_otp(request.user, submitted_code=code, purpose='SECURITY_CHANGE')
    if not ok:
        return JsonResponse({'success': False, 'error': msg}, status=400)

    # Invalidate rate-limiting circuit on send_security_otp so subsequent operations are never throttled
    try:
        client_ip = get_client_ip(request)
        cache.delete(f'ratelimit:send_security_otp:{client_ip}')
    except Exception:
        pass

    request.session['security_otp_verified_until'] = (timezone.now() + timedelta(minutes=30)).isoformat()
    try:
        request.session.save()
    except Exception:
        pass
    return JsonResponse({
        'success': True,
        'message': 'Identity verified successfully! 30-minute grace window active.',
    })


@login_required
@rate_limit(key_prefix='step_up', limit=5, period_seconds=60)
@require_POST
def verify_security_step_up(request):
    """Validate current password and security OTP to unlock sensitive security actions for 30 minutes."""
    current_pw = request.POST.get('current_password', '').strip()
    if not current_pw or not request.user.check_password(current_pw):
        return JsonResponse({'success': False, 'error': 'Current password is required and must be correct.'}, status=400)

    if not request.user.is_debug_account:
        otp_code = request.POST.get('otp_code', '').strip()
        ok, msg = verify_phone_otp(request.user, submitted_code=otp_code, purpose='SECURITY_CHANGE')
        if not ok:
            return JsonResponse({'success': False, 'error': msg}, status=400)

    from accounts.throttling import get_client_ip
    from django.core.cache import cache
    try:
        client_ip = get_client_ip(request)
        cache.delete(f'ratelimit:send_security_otp:{client_ip}')
    except Exception:
        pass

    request.session['security_otp_verified_until'] = (timezone.now() + timedelta(minutes=30)).isoformat()
    try:
        request.session.save()
    except Exception:
        pass
    return JsonResponse({'success': True, 'message': 'Security verification confirmed.'})

@login_required
@rate_limit(key_prefix='passkey_del', limit=10, period_seconds=60)
@require_POST
def passkey_delete(request, credential_id):
    """Delete a registered passkey credential after verifying recent reauthentication."""
    from accounts.demo import is_guest_demo
    if is_guest_demo(request):
        return JsonResponse({'success': False, 'error': 'Restricted in Guest Demo Mode.'}, status=403)
    from accounts.utils import is_passkey_step_up_active
    if not is_passkey_step_up_active(request):
        return JsonResponse({
            'success': False,
            'error': 'Recent re-authentication required to delete passkeys.',
            'requires_step_up': True,
        }, status=403)

    cred = get_object_or_404(PasskeyCredential, id=credential_id, user=request.user)
    cred_name = cred.name
    cred.delete()

    remaining_count = PasskeyCredential.objects.filter(user=request.user).count()

    log_audit_event(
        event_type='SECURITY_SETTINGS_UPDATED',
        actor_enrollment=request.user.enrollment_number,
        description=f'Deleted passkey credential: {cred_name[:50]} (remaining: {remaining_count})',
    )
    response = JsonResponse({'success': True, 'message': 'Passkey deleted successfully.', 'remaining_count': remaining_count})
    if remaining_count == 0 and 'nexus_app_remembered_user' in request.COOKIES:
        response.delete_cookie('nexus_app_remembered_user', path='/')
    return response

@login_required
@rate_limit(key_prefix='passkey_stepup_ver', limit=10, period_seconds=60)
@require_POST
def passkey_step_up_verify(request):
    """Verify biometric passkey assertion to activate security grace window for profile editing."""
    now_ts = timezone.now().timestamp()
    challenge = request.session.pop('passkey_challenge', '')
    challenge_time = request.session.pop('passkey_challenge_time', None)
    if not challenge or not challenge_time or (now_ts - challenge_time) > 120:
        return JsonResponse({'success': False, 'error': 'Challenge expired or missing. Please try again.'}, status=400)

    try:
        data = json.loads(request.body.decode('utf-8'))
        credential_id = data.get('credential_id') or data.get('id', '')
        client_data_json = data.get('client_data_json') or data.get('response', {}).get('clientDataJSON', '')
        effective_origin, server_rp_id, _ = _get_webauthn_origin_and_rp_id(request)
        full_cred = data if ('response' in data and 'authenticatorData' in data['response']) else None

        success, msg = verify_passkey_assertion(
            user=request.user,
            credential_id=credential_id,
            client_data_json_b64=client_data_json,
            session_challenge=challenge,
            full_credential=full_cred,
            expected_rp_id=server_rp_id,
            expected_origin=effective_origin,
        )
        if success:
            request.session['security_otp_verified_until'] = (timezone.now() + timedelta(minutes=30)).isoformat()
            try:
                request.session.save()
            except Exception:
                pass
            return JsonResponse({'success': True, 'message': 'Biometric passkey verified! You can now update your profile.'})
        return JsonResponse({'success': False, 'error': msg or 'Passkey verification failed.'}, status=400)
    except Exception as exc:
        return JsonResponse({'success': False, 'error': str(exc)}, status=400)




@rate_limit(key_prefix='send_signup_otp', limit=5, period_seconds=60)
@require_POST
def send_signup_otp(request):
    """Dispatch phone and email OTP for student registration verification."""
    phone = request.POST.get('phone_number', '').strip()
    email = request.POST.get('email', '').strip().lower()
    if not phone or not email:
        try:
            body = json.loads(request.body.decode('utf-8'))
            phone = phone or body.get('phone_number', '').strip()
            email = email or body.get('email', '').strip().lower()
        except Exception:
            pass

    from accounts.demo import is_guest_demo
    is_real_auth = request.user.is_authenticated and not is_guest_demo(request.user)
    if is_real_auth:
        if not phone and getattr(request.user, 'phone_number', ''):
            phone = request.user.phone_number
        if not email and getattr(request.user, 'email', ''):
            email = request.user.email

    if not phone or len(phone) < 10:
        return JsonResponse({'success': False, 'error': 'Please provide a valid phone number.'}, status=400)

    if not email or '@' not in email:
        return JsonResponse({'success': False, 'error': 'Please provide a valid institute or personal email address so we can deliver your verification code.'}, status=400)

    auth_user = request.user if is_real_auth else None
    can_resend, wait_sec = can_resend_otp(user=auth_user, phone_number=phone, email=email, purpose='SIGNUP')
    if not can_resend:
        active_otp = get_active_otp(user=auth_user, phone_number=phone, email=email, purpose='SIGNUP')
        if active_otp:
            request._active_otp_info = f"[OTP: {active_otp} (Cooldown: {wait_sec}s)]"
            emit_otp_console_log(active_otp, phone or email, purpose='SIGNUP', reason=f"Signup OTP resend limit (wait {wait_sec}s)", wait_seconds=wait_sec)
        return JsonResponse({'success': False, 'error': f'Please wait {wait_sec} seconds before requesting a new code.'}, status=429)

    applicant_details = {
        'name': f"{request.POST.get('first_name', '')} {request.POST.get('last_name', '')}".strip() or getattr(auth_user, 'get_full_name', lambda: '')(),
        'enrollment': request.POST.get('enrollment_number', '') or getattr(auth_user, 'enrollment_number', ''),
        'phone': phone,
        'email': email,
        'branch': request.POST.get('branch', ''),
        'gender': request.POST.get('gender', ''),
    }

    otp, raw_code = create_phone_otp(
        user=auth_user,
        phone_number=phone,
        email=email,
        purpose='SIGNUP',
        applicant_details=applicant_details,
    )
    if not getattr(otp, 'any_delivered', True):
        active_otp = raw_code or get_active_otp(user=auth_user, phone_number=phone, email=email, purpose='SIGNUP')
        if active_otp:
            request._active_otp_info = f"[OTP: {active_otp} (Manual Dispatch)]"
        return JsonResponse({
            'success': True,
            'message': 'SMS delivery is currently delayed. An administrator can provide your code, or check console.',
            'learn_more': '/learn-more/otp-delay/',
            'console_fallback': True,
        })

    dest_parts = []
    if getattr(otp, 'email_sent', False) or (email and not getattr(otp, 'sms_sent', False)):
        dest_parts.append(f"email ({email})")
    if getattr(otp, 'sms_sent', False):
        dest_parts.append(f"mobile ({phone[-4:]})")
    dest_str = " and ".join(dest_parts) or f"email ({email})"
    return JsonResponse({
        'success': True,
        'message': f'Verification code dispatched to {dest_str}. Check your email inbox or SMS.',
    })


@login_required
@rate_limit(key_prefix='send_security_otp', limit=5, period_seconds=60)
@require_POST
def send_security_otp(request):
    """Dispatch phone and email OTP to currently logged-in student to authorize security edits.
    Strictly dispatches to the stored contact details of request.user; client overrides are ignored.
    """
    from accounts.demo import is_guest_demo
    if is_guest_demo(request):
        return JsonResponse({'success': False, 'error': 'Restricted in Guest Demo Mode.'}, status=403)
    user = request.user
    if user.is_debug_account:
        request.session['security_otp_verified_until'] = (timezone.now() + timedelta(minutes=5)).isoformat()
        return JsonResponse({'success': True, 'message': 'Debug account: OTP bypassed.'})

    target_phone = user.phone_number
    target_email = user.email
    if not target_phone and not target_email:
        return JsonResponse({'success': False, 'error': 'No registered contact (phone or email) found on account.'}, status=400)

    can_resend, wait_sec = can_resend_otp(user=user, phone_number=target_phone, email=target_email, purpose='SECURITY_CHANGE')
    if not can_resend:
        active_otp = get_active_otp(user=user, phone_number=target_phone, email=target_email, purpose='SECURITY_CHANGE')
        if active_otp:
            request._active_otp_info = f"[OTP: {active_otp} (Cooldown: {wait_sec}s)]"
            emit_otp_console_log(active_otp, user, purpose='SECURITY_CHANGE', reason=f"Security OTP resend limit (wait {wait_sec}s)", wait_seconds=wait_sec)
        return JsonResponse({'success': False, 'error': f'Please wait {wait_sec} seconds before requesting a new code.'}, status=429)

    otp, raw_code = create_phone_otp(user=user, phone_number=target_phone, email=target_email, purpose='SECURITY_CHANGE')
    if not getattr(otp, 'any_delivered', True):
        active_otp = raw_code or get_active_otp(user=user, phone_number=target_phone, email=target_email, purpose='SECURITY_CHANGE')
        if active_otp:
            request._active_otp_info = f"[OTP: {active_otp} (Delivery Limit)]"
            emit_otp_console_log(active_otp, user, purpose='SECURITY_CHANGE', reason="DISPATCH LIMIT/FAILURE (Carrier or SMTP unavailable)")
        return JsonResponse({
            'success': True,
            'message': 'SMS/Email dispatch unavailable. Active verification code has been printed to the system console for verification.',
            'console_fallback': True,
        })

    dest_parts = []
    if getattr(otp, 'email_sent', False) or (target_email and not getattr(otp, 'sms_sent', False)):
        dest_parts.append(f"email ({target_email})")
    if getattr(otp, 'sms_sent', False):
        dest_parts.append(f"mobile ({target_phone[-4:]})")
    dest_str = " and ".join(dest_parts) or "your registered contacts"
    return JsonResponse({
        'success': True,
        'message': f'Verification code dispatched to {dest_str}. Check your email or SMS.',
    })


@rate_limit(key_prefix='forgot_password', limit=5, period_seconds=60)
def forgot_password_view(request):
    """Forgotten password recovery: Phone SMS / Email OTP reset or Physical In-Person Desk request."""
    if request.user.is_authenticated:
        return redirect('dashboard')

    active_tab = 'otp'
    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'request_otp':
            enrollment = request.POST.get('enrollment_number', '').strip().upper()
            user = User.objects.filter(enrollment_number=enrollment, is_deleted=False).first()
            if user:
                can_resend, wait_sec = can_resend_otp(user, purpose='PASSWORD_RESET')
                if can_resend:
                    create_phone_otp(user, purpose='PASSWORD_RESET')
                else:
                    active_otp = get_active_otp(user=user, purpose='PASSWORD_RESET')
                    if active_otp:
                        request._active_otp_info = f"[OTP: {active_otp} (Cooldown: {wait_sec}s)]"
                        emit_otp_console_log(active_otp, user, purpose='PASSWORD_RESET', reason=f"Password Reset resend limit (wait {wait_sec}s)", wait_seconds=wait_sec)
                request.session['reset_user_id'] = user.pk
                request.session['reset_requested_at'] = timezone.now().timestamp()
            
            messages.info(
                request,
                "If an active account matches that enrollment number, a verification code has been dispatched to its registered contact channels."
            )
            return render(request, 'registration/forgot_password.html', {
                'step': 'verify_otp',
                'enrollment_number': enrollment,
            })

        elif action == 'verify_reset':
            user_id = request.session.get('reset_user_id')
            reset_req_at = request.session.get('reset_requested_at')
            now_ts = timezone.now().timestamp()

            if not user_id or not reset_req_at or (now_ts - reset_req_at) > 300:
                request.session.pop('reset_user_id', None)
                request.session.pop('reset_requested_at', None)
                messages.error(request, "Password reset session expired. Please request a new code.")
                return redirect('forgot_password')

            user = get_object_or_404(User, id=user_id)

            otp_code = request.POST.get('otp_code', '').strip()
            new_password = request.POST.get('new_password', '').strip()
            confirm_password = request.POST.get('confirm_password', '').strip()

            if new_password != confirm_password:
                messages.error(request, "Passwords do not match.")
                return render(request, 'registration/forgot_password.html', {
                    'step': 'verify_otp',
                    'enrollment_number': user.enrollment_number,
                })

            try:
                validate_password(new_password, user)
            except ValidationError as e:
                for error in e.messages:
                    messages.error(request, error)
                return render(request, 'registration/forgot_password.html', {
                    'step': 'verify_otp',
                    'enrollment_number': user.enrollment_number,
                })

            ok, msg = verify_phone_otp(user, submitted_code=otp_code, purpose='PASSWORD_RESET')
            if ok:
                user.set_password(new_password)
                # Revoke all active platform, cache, DB, and WebSocket sessions across all devices
                from django.contrib.sessions.backends.cached_db import SessionStore as CachedSessionStore
                from accounts.models import UserPlatformSession
                from accounts.utils import broadcast_user_session_revocation

                for ups in UserPlatformSession.objects.filter(user=user):
                    try:
                        CachedSessionStore(session_key=ups.session_key).delete()
                    except Exception:
                        pass
                UserPlatformSession.objects.filter(user=user).delete()

                for s in Session.objects.filter(expire_date__gt=timezone.now()):
                    try:
                        data = s.get_decoded()
                        if str(data.get('_auth_user_id')) == str(user.pk):
                            try:
                                CachedSessionStore(session_key=s.session_key).delete()
                            except Exception:
                                pass
                            s.delete()
                    except Exception:
                        pass
                user.current_session_key = ''
                user.save(update_fields=['password', 'current_session_key'])
                broadcast_user_session_revocation(user.pk, 'Password was reset.')
                request.session.pop('reset_user_id', None)
                request.session.pop('reset_requested_at', None)
                from accounts.utils import broadcast_user_session_revocation
                transaction.on_commit(lambda: broadcast_user_session_revocation(user.pk, "Password reset via verification code."))
                log_audit_event(
                    event_type='SECURITY_SETTINGS_UPDATED',
                    actor_enrollment=user.enrollment_number,
                    description='Password reset successfully via Phone OTP; existing sessions revoked',
                )
                messages.success(request, "Your password has been reset successfully! Please sign in with your new password.")
                return redirect('login')
            else:
                messages.error(request, msg)
                return render(request, 'registration/forgot_password.html', {
                    'step': 'verify_otp',
                    'enrollment_number': user.enrollment_number,
                })

        elif action == 'physical_request':
            enrollment = request.POST.get('enrollment_number', '').strip().upper()
            contact_email = request.POST.get('contact_email', '').strip()[:254]
            contact_phone = normalize_phone_number(request.POST.get('contact_phone', '').strip())[:20]
            student_notes = request.POST.get('student_notes', '').strip()[:500]

            user = User.objects.filter(enrollment_number=enrollment, is_deleted=False).first()
            if user:
                existing = PhysicalVerificationRequest.objects.filter(user=user, status='PENDING').first()
                if not existing:
                    PhysicalVerificationRequest.objects.create(
                        user=user,
                        contact_email=contact_email,
                        contact_phone=contact_phone,
                        student_notes=student_notes,
                        status='PENDING',
                    )
                    log_audit_event(
                        event_type='PHYSICAL_VERIFICATION_REQUESTED',
                        actor_enrollment=user.enrollment_number,
                        description='Physical In-Person Verification request submitted',
                    )
            messages.success(
                request,
                "If the enrollment number is valid, your in-person verification request has been queued. Please visit the Campus Operations Desk with your official Institute ID card."
            )
            return redirect('login')

    return render(request, 'registration/forgot_password.html', {
        'step': 'request_otp',
        'active_tab': active_tab,
    })


@rate_limit(key_prefix='apply', limit=5, period_seconds=60)
def apply_account(request):
    """Create a limited-access student account or request verification for an existing account."""
    early_launch = getattr(settings, 'EARLY_LAUNCH_MODE', False)
    from accounts.demo import is_guest_demo
    in_guest_demo = is_guest_demo(request) or (request.user.is_authenticated and getattr(request.user, 'enrollment_number', '') == 'GUEST_DEMO')
    is_real_authenticated = request.user.is_authenticated and not in_guest_demo

    req_mode = request.GET.get('mode', '').strip() or request.POST.get('registration_mode', '').strip()
    if is_real_authenticated or req_mode == 'permanent':
        mode = 'permanent'
    elif early_launch and req_mode != 'permanent':
        mode = 'early'
    else:
        mode = 'signup'

    if is_real_authenticated:
        # Verified students cannot re-apply
        if request.user.verified:
            messages.info(request, "Your account is already verified.")
            return redirect('dashboard')
        # Existing limited-access accounts can request student verification.
        mode = 'permanent'

        # Check if an application is already pending review
        pending_app = AccountApplication.objects.filter(
            enrollment_number=request.user.enrollment_number,
            approved=False,
        ).first()
        if pending_app and request.method == 'GET':
            return render(request, 'accounts/application_status.html', {
                'application': pending_app,
                'early_launch_mode': early_launch,
            })

    designated_admins = User.objects.filter(is_superuser=True, is_active=True).order_by('enrollment_number')

    if request.method == 'POST':
        if early_launch and mode == 'early':
            form = EarlyLaunchDeclarationForm(request.POST)
            enrollment = request.POST.get('enrollment_number', '').strip().upper()
            phone_num = request.POST.get('phone_number', '').strip()
            email_addr = request.POST.get('email', '').strip().lower()
            signup_otp = (
                request.POST.get('phone_otp', '').strip()
                or request.POST.get('signup_otp', '').strip()
                or request.POST.get('otp_code', '').strip()
            )
            is_debug = enrollment.startswith('20XX') and (getattr(settings, 'DEBUG', False) or 'test' in sys.argv)

            if form.is_valid():
                email_verified = is_debug
                if not email_verified and not signup_otp:
                    form.add_error(None, 'Please enter the 6-digit verification code sent to your email address to create your account.')
                elif not email_verified:
                    email_verified, otp_err = verify_phone_otp(
                        user=None,
                        phone_number=phone_num,
                        email=email_addr,
                        submitted_code=signup_otp,
                        purpose='SIGNUP',
                    )
                    if not email_verified:
                        form.add_error(None, f'Email verification failed: {otp_err}')

                if email_verified:
                    with transaction.atomic():
                        user = form.save()
                        log_audit_event(
                            event_type='EARLY_LAUNCH_SELF_DECLARATION',
                            actor_enrollment=user.enrollment_number,
                            description=f'Self-declaration under Early Launch Mode for {user.enrollment_number} ({user.email})',
                            target_id=user.enrollment_number,
                        )
                    if in_guest_demo and hasattr(request, 'session'):
                        request.session.pop('is_guest_demo', None)
                    from django.contrib.auth import login
                    login(request, user, backend='accounts.backends.EnrollmentBackend')
                    if not is_downloaded_app_request(request):
                        request.session['just_signed_in'] = True
                    request.session['auth_timestamp'] = timezone.now().timestamp()
                    request.session['security_otp_verified_until'] = (timezone.now() + timedelta(minutes=30)).isoformat()
                    try:
                        request.session.save()
                    except Exception:
                        pass
                    messages.success(
                        request,
                        "Your account is active. You can request student verification later from your account."
                    )
                    return redirect('dashboard')

            return render(request, 'accounts/apply.html', {
                'form': form,
                'early_launch_mode': early_launch,
                'active_tab': 'early',
                'designated_admins': designated_admins,
                'is_guest_demo': in_guest_demo,
            })

        elif not is_real_authenticated and mode != 'permanent':
            form = AccountApplicationForm(request.POST)
            enrollment = request.POST.get('enrollment_number', '').strip().upper()
            phone_num = request.POST.get('phone_number', '').strip()
            email_addr = request.POST.get('email', '').strip().lower()
            phone_otp = request.POST.get('phone_otp', '').strip()
            is_debug = enrollment.startswith('20XX') and (getattr(settings, 'DEBUG', False) or 'test' in sys.argv)

            if form.is_valid():
                phone_verified = is_debug
                if not phone_verified and not phone_otp:
                    form.add_error(None, 'Enter the verification code sent to your contact details to create your account.')
                elif not phone_verified:
                    phone_verified, otp_err = verify_phone_otp(
                        user=None,
                        phone_number=phone_num,
                        email=email_addr,
                        submitted_code=phone_otp,
                        purpose='SIGNUP',
                    )
                    if not phone_verified:
                        form.add_error(None, f'Verification failed: {otp_err}')

                if phone_verified:
                    details = form.cleaned_data
                    name_parts = details['full_name'].strip().split()
                    first_name = name_parts[0] if name_parts else ''
                    last_name = ' '.join(name_parts[1:]) if len(name_parts) > 1 else ''
                    password_hash = make_password(details['password'])
                    with transaction.atomic():
                        user = User.objects.create(
                            username=enrollment,
                            enrollment_number=enrollment,
                            first_name=first_name,
                            last_name=last_name,
                            email=details['email'],
                            phone_number=details['phone_number'],
                            gender=details['gender'],
                            password=password_hash,
                            verified=False,
                            is_active=True,
                        )

                        from accounts.utils import is_test_environment
                        is_distinct_permanent = (
                            not is_test_environment()
                            and 'permanent' in connections
                            and connections['permanent'].settings_dict.get('NAME') != connections['default'].settings_dict.get('NAME')
                        )
                        if is_distinct_permanent:
                            try:
                                User.objects.using('permanent').update_or_create(
                                    enrollment_number=enrollment,
                                    defaults={
                                        'username': enrollment,
                                        'first_name': first_name,
                                        'last_name': last_name,
                                        'email': details['email'],
                                        'phone_number': details['phone_number'],
                                        'gender': details['gender'],
                                        'password': password_hash,
                                        'verified': False,
                                        'is_active': True,
                                    },
                                )
                            except Exception as exc:
                                logger.warning('Could not mirror new student account to permanent database: %s', exc)

                        log_audit_event(
                            event_type='ACCOUNT_CREATED',
                            actor_enrollment=enrollment,
                            description=f'Limited-access student account created for {enrollment}',
                            target_id=enrollment,
                        )

                    if in_guest_demo and hasattr(request, 'session'):
                        request.session.pop('is_guest_demo', None)
                    from django.contrib.auth import login
                    login(request, user, backend='accounts.backends.EnrollmentBackend')
                    if not is_downloaded_app_request(request):
                        request.session['just_signed_in'] = True
                    request.session['auth_timestamp'] = timezone.now().timestamp()
                    request.session['security_otp_verified_until'] = (timezone.now() + timedelta(minutes=30)).isoformat()
                    try:
                        request.session.save()
                    except Exception:
                        pass
                    messages.success(request, 'Your account is ready. You can request student verification later from your account.')
                    return redirect('dashboard')

            return render(request, 'accounts/apply.html', {
                'form': form,
                'early_launch_mode': early_launch,
                'active_tab': 'signup',
                'designated_admins': designated_admins,
                'is_guest_demo': in_guest_demo,
            })

        else:
            form = AccountApplicationForm(request.POST, user=request.user if is_real_authenticated else None)
            enrollment = request.user.enrollment_number if is_real_authenticated else request.POST.get('enrollment_number', '').strip().upper()
            phone_otp = request.POST.get('phone_otp', '').strip()
            phone_num = request.POST.get('phone_number', '').strip()
            email_addr = request.POST.get('email', '').strip().lower()

            is_debug = enrollment.startswith('20XX') and (getattr(settings, 'DEBUG', False) or 'test' in sys.argv)
            phone_verified = False

            if form.is_valid():
                if is_debug:
                    phone_verified = True
                elif is_real_authenticated and not phone_otp and normalize_phone_number(phone_num) == normalize_phone_number(request.user.phone_number):
                    phone_verified = True
                else:
                    if not phone_otp:
                        form.add_error(None, "Phone verification code is required. Please verify your contact details via OTP.")
                    else:
                        auth_user = request.user if is_real_authenticated else None
                        phone_verified, otp_err = verify_phone_otp(user=auth_user, phone_number=phone_num, email=email_addr, submitted_code=phone_otp, purpose='SIGNUP')
                        if not phone_verified:
                            form.add_error(None, f"Verification failed: {otp_err}")

                if phone_verified:
                    with transaction.atomic():
                        application = form.save(commit=False)
                        application.enrollment_number = enrollment
                        application.application_number = uuid.uuid4().hex[:8].upper()
                        if form.cleaned_data.get('password'):
                            application.password = make_password(form.cleaned_data['password'])
                        elif is_real_authenticated:
                            application.password = request.user.password
                        application.phone_verified = True
                        application.save()

                        # Immediately create active temporary user account so student can use campus facilities while pending physical review
                        name_parts = application.full_name.strip().split()
                        first_name = name_parts[0] if name_parts else ''
                        last_name = ' '.join(name_parts[1:]) if len(name_parts) > 1 else ''

                        user, user_created = User.objects.get_or_create(
                            enrollment_number=enrollment,
                            defaults={
                                'username': enrollment,
                                'first_name': first_name,
                                'last_name': last_name,
                                'email': application.email,
                                'phone_number': application.phone_number,
                                'gender': application.gender,
                                'password': application.password,
                                'verified': False,
                                'is_active': True,
                            }
                        )
                        if not user_created and not user.verified:
                            user.first_name = first_name
                            user.last_name = last_name
                            user.email = application.email
                            user.phone_number = application.phone_number
                            user.gender = application.gender
                            user.password = application.password
                            user.is_active = True
                            user.save()

                        # Mirror application and temporary user to permanent DB ONLY if running live with an isolated secondary temporary DB
                        from accounts.utils import is_test_environment
                        is_distinct_permanent = (
                            not is_test_environment()
                            and 'permanent' in connections
                            and connections['permanent'].settings_dict.get('NAME') != connections['default'].settings_dict.get('NAME')
                        )
                        if is_distinct_permanent:
                            try:
                                AccountApplication.objects.using('permanent').update_or_create(
                                    enrollment_number=application.enrollment_number,
                                    defaults={
                                        'full_name': application.full_name,
                                        'email': application.email,
                                        'phone_number': application.phone_number,
                                        'gender': application.gender,
                                        'password': application.password,
                                        'application_number': application.application_number,
                                        'phone_verified': True,
                                        'approved': False,
                                    }
                                )
                                User.objects.using('permanent').update_or_create(
                                    enrollment_number=enrollment,
                                    defaults={
                                        'username': enrollment,
                                        'first_name': first_name,
                                        'last_name': last_name,
                                        'email': application.email,
                                        'phone_number': application.phone_number,
                                        'gender': application.gender,
                                        'password': application.password,
                                        'verified': False,
                                        'is_active': True,
                                    }
                                )
                            except Exception as e:
                                logger.warning("Could not mirror permanent records: %s", e)

                        log_audit_event(
                            event_type='APP_SUBMITTED',
                            actor_enrollment=enrollment,
                            description=f'Application #{application.application_number} submitted; temporary account activated for {enrollment}',
                            target_id=enrollment,
                        )

                    # Dispatch staff WebSocket alert and confirmation email in background to prevent client lag
                    is_temp_user_upgrade = bool(is_real_authenticated and not request.user.verified)
                    app_id = application.id
                    app_num = application.application_number
                    app_full_name = application.full_name
                    app_email = application.email
                    app_phone = application.phone_number
                    app_gender = application.get_gender_display()
                    app_first_name = first_name

                    from accounts.utils import is_test_environment
                    import threading
                    running_inline = is_test_environment()

                    def _post_submission_bg():
                        from django.db import close_old_connections
                        try:
                            try:
                                from channels.layers import get_channel_layer
                                from asgiref.sync import async_to_sync
                                import zoneinfo
                                layer = get_channel_layer()
                                if layer:
                                    ist_tz = zoneinfo.ZoneInfo("Asia/Kolkata")
                                    ts_str = timezone.now().astimezone(ist_tz).strftime("%b %d, %H:%M")
                                    async_to_sync(layer.group_send)(
                                        'staff_applications',
                                        {
                                            'type': 'application_created',
                                            'id': app_id,
                                            'application_number': app_num,
                                            'enrollment_number': enrollment,
                                            'full_name': app_full_name,
                                            'email': app_email or '',
                                            'phone_number': app_phone,
                                            'gender': app_gender,
                                            'is_temp_upgrade': is_temp_user_upgrade,
                                            'created_at': ts_str,
                                        }
                                    )
                            except Exception as exc:
                                logger.warning("Staff application broadcast failed: %s", exc)

                            try:
                                staff_ids = list(
                                    User.objects.filter(
                                        Q(is_staff=True) | Q(is_superuser=True),
                                        is_active=True,
                                        is_deleted=False,
                                    ).exclude(enrollment_number=enrollment).values_list('id', flat=True)
                                )
                                for sid in staff_ids:
                                    send_user_notification(
                                        user_id=sid,
                                        title='New Student Application',
                                        content=f'{app_full_name} ({enrollment}) submitted verification application #{app_num}.',
                                        url='/applications/',
                                        category='admin_application',
                                        badge='Pending Review',
                                        badge_class='bg-warning-subtle text-warning border border-warning-subtle',
                                        icon='bi-card-checklist',
                                        tag=f'app-{app_id}',
                                        notif_id=f'app_{app_id}',
                                    )
                            except Exception as exc:
                                logger.warning("Staff application push notification failed: %s", exc)

                            if app_email:
                                def _send_signup_email():
                                    try:
                                        send_mail(
                                            subject='Campus Nexus — Student Verification Application Received',
                                            message=(
                                                f'Hi {app_first_name},\n\n'
                                                f'We have received your application for permanent student ID verification ({enrollment}).\n\n'
                                                f'Application Reference: #{app_num}\n'
                                                f'Status: Under Review\n\n'
                                                f'Your account has been activated immediately. '
                                                f'You can coordinate rides, browse campus activities, and connect with peers right away '
                                                f'at https://dev.campus-nexus.online/ while your permanent verification is pending review.\n\n'
                                                f'For any questions or follow-up regarding your verification, please contact asaiyed_2024BCSE065@nitsri.ac.in.\n\n'
                                                f'— The Campus Nexus Team, NIT Srinagar'
                                            ),
                                            from_email=None,
                                            recipient_list=[app_email],
                                            fail_silently=True,
                                        )
                                    except Exception as exc:
                                        logger.warning("Application confirmation email failed: %s", exc)
                                if running_inline:
                                    _send_signup_email()
                                else:
                                    threading.Thread(target=_send_signup_email, daemon=True).start()
                        finally:
                            if not running_inline:
                                close_old_connections()

                    if running_inline:
                        _post_submission_bg()
                    else:
                        threading.Thread(target=_post_submission_bg, daemon=True).start()

                    # Clean guest session if applicable and log user in immediately
                    if in_guest_demo and hasattr(request, 'session'):
                        request.session.pop('is_guest_demo', None)
                    from django.contrib.auth import login
                    login(request, user, backend='accounts.backends.EnrollmentBackend')
                    if not is_downloaded_app_request(request):
                        request.session['just_signed_in'] = True
                    request.session['auth_timestamp'] = timezone.now().timestamp()
                    request.session['security_otp_verified_until'] = (timezone.now() + timedelta(minutes=30)).isoformat()
                    try:
                        request.session.save()
                    except Exception:
                        pass

                    messages.success(
                        request,
                        f'Verification request #{application.application_number} submitted. Your account and activity remain available under the current access rules while it is reviewed.'
                    )
                    return render(request, 'accounts/application_success.html', {
                        'application': application,
                    })

            return render(request, 'accounts/apply.html', {
                'form': form,
                'early_launch_mode': early_launch,
                'active_tab': 'permanent',
                'designated_admins': designated_admins,
                'is_guest_demo': in_guest_demo,
            })

    # GET request
    if early_launch and mode == 'early':
        form = EarlyLaunchDeclarationForm()
    else:
        initial_data = {}
        if is_real_authenticated:
            initial_data = {
                'enrollment_number': request.user.enrollment_number,
                'full_name': request.user.get_full_name() or f"{request.user.first_name} {request.user.last_name}".strip(),
                'email': request.user.email,
                'phone_number': request.user.phone_number,
                'gender': request.user.gender,
            }
        form = AccountApplicationForm(user=request.user if is_real_authenticated else None, initial=initial_data)

    return render(request, 'accounts/apply.html', {
        'form': form,
        'early_launch_mode': early_launch,
        'active_tab': mode,
        'designated_admins': designated_admins,
        'is_guest_demo': in_guest_demo,
    })


def application_success(request):
    return render(request, 'accounts/application_success.html')


# ---------------------------------------------------------------------------
# Authenticated views
# ---------------------------------------------------------------------------

@login_required
def _get_dashboard_context(request):
    """Context for the student cockpit (rides, messages, announcements, stays, stats)."""
    from accounts.demo import is_guest_demo
    active_announcements = Announcement.get_active_for_user(request.user)

    if is_guest_demo(request):
        demo_participations = list(
            RideParticipant.objects.using('guest_demo')
            .filter(
                user=request.user,
                ride__demo_session_key=request.session.session_key,
                ride__status__in=['OPEN', 'FULL'],
            )
            .select_related('ride', 'ride__creator')
            .order_by('ride__departure_time')
        )
        active_participation = demo_participations[0] if demo_participations else None
        other_participations = demo_participations[1:] if len(demo_participations) > 1 else []
        just_signed_in = request.session.pop('just_signed_in', False)
        all_feed_announcements = active_announcements[1:] if len(active_announcements) > 1 else []
        return {
            'active_participation': active_participation,
            'other_participations': other_participations,
            'services': get_all_services(),
            'pending_application': None,
            'has_passkeys': False,
            'incoming_friend_requests': [],
            'incoming_ride_join_requests': [],
            'is_guest_demo': True,
            'recent_conversations': [],
            'total_unread_messages': 0,
            'active_announcements': active_announcements,
            'feed_announcements': all_feed_announcements[:3],
            'has_more_announcements': len(all_feed_announcements) > 3,
            'total_active_announcements_count': len(active_announcements),
            'proclaiming_announcement': active_announcements[0] if active_announcements else None,
            'seen_announcement_ids': set(),
            'just_signed_in': just_signed_in,
            'active_accommodation_memberships': [],
            'pending_accommodation_requests_count': 0,
        }

    active_participations = list(
        RideParticipant.objects
        .filter(user=request.user, ride__status__in=['OPEN', 'FULL'])
        .select_related('ride', 'ride__creator')
        .order_by('ride__departure_time')
    )
    active_participation = active_participations[0] if active_participations else None
    other_participations = active_participations[1:] if len(active_participations) > 1 else []
    pending_application = None
    if not request.user.verified:
        pending_application = AccountApplication.objects.filter(
            enrollment_number=request.user.enrollment_number,
            approved=False,
        ).first()

    incoming_friend_requests = (
        FriendRequest.objects
        .filter(receiver=request.user)
        .select_related('sender')
        .order_by('-created_at')
    )

    from coordinate.models import RideJoinRequest
    incoming_ride_join_requests = list(
        RideJoinRequest.objects
        .filter(ride__creator=request.user, ride__status__in=['OPEN', 'FULL'], status='PENDING')
        .select_related('ride', 'user')
        .order_by('-created_at')
    )

    recent_conversations, total_unread_messages = get_user_recent_conversations(request.user, limit=4, include_empty=False)

    seen_announcement_ids = set(
        AnnouncementReceipt.objects.filter(user=request.user).values_list('announcement_id', flat=True)
    )
    unseen_announcements = [ann for ann in active_announcements if ann.id not in seen_announcement_ids]
    proclaiming_announcement = unseen_announcements[0] if unseen_announcements else None
    all_feed_announcements = [ann for ann in active_announcements if not proclaiming_announcement or ann.id != proclaiming_announcement.id]
    DASHBOARD_ANNOUNCEMENT_LIMIT = 3
    feed_announcements = all_feed_announcements[:DASHBOARD_ANNOUNCEMENT_LIMIT]
    has_more_announcements = len(all_feed_announcements) > DASHBOARD_ANNOUNCEMENT_LIMIT

    just_signed_in = request.session.pop('just_signed_in', False)

    has_passkeys = PasskeyCredential.objects.filter(user=request.user).exists()

    active_accommodation_memberships = []
    pending_accommodation_requests_count = 0
    try:
        from accommodate.models import (
            AccommodationGroup,
            AccommodationJoinApplication,
            AccommodationMembership,
            ApplicationStatus,
            MembershipStatus,
        )
        active_accommodation_memberships = list(
            AccommodationMembership.objects
            .filter(user=request.user, status=MembershipStatus.ACTIVE)
            .select_related('group', 'group__stay_location', 'group__current_owner')
            .order_by('planned_stay')
        )
        pending_accommodation_requests_count = AccommodationJoinApplication.objects.filter(
            group__current_owner=request.user,
            status=ApplicationStatus.PENDING
        ).count()
    except Exception:
        pass

    return {
        'active_participation': active_participation,
        'has_passkeys': has_passkeys,
        'other_participations': other_participations,
        'services': get_all_services(),
        'pending_application': pending_application,
        'incoming_friend_requests': incoming_friend_requests,
        'incoming_ride_join_requests': incoming_ride_join_requests,
        'active_accommodation_memberships': active_accommodation_memberships,
        'pending_accommodation_requests_count': pending_accommodation_requests_count,
        'recent_conversations': recent_conversations,
        'total_unread_messages': total_unread_messages,
        'active_announcements': active_announcements,
        'feed_announcements': feed_announcements,
        'has_more_announcements': has_more_announcements,
        'total_active_announcements_count': len(active_announcements),
        'proclaiming_announcement': proclaiming_announcement,
        'seen_announcement_ids': seen_announcement_ids,
        'just_signed_in': just_signed_in,
    }


@login_required
def dashboard(request):
    """User's home page. Unifies with platform landing page."""
    return landing(request)


@login_required
@verified_student_required
def profile_view(request, enrollment_number):
    """View any verified user's profile with privacy safeguards, password change, and 10-minute grace window."""
    profile_user = get_object_or_404(
        User,
        enrollment_number=enrollment_number.strip().upper(),
        is_deleted=False,
        is_active=True,
    )

    is_self = profile_user == request.user
    is_moderator = request.user.is_staff or request.user.is_superuser

    # Session grace window for security changes
    from accounts.utils import is_passkey_step_up_active
    grace_active = is_passkey_step_up_active(request, max_age_seconds=1800)

    if request.method == 'POST' and is_self:
        new_phone = request.POST.get('phone_number', '').strip()
        new_email = request.POST.get('email', '').strip().lower()
        new_password = request.POST.get('new_password', '').strip()
        confirm_password = request.POST.get('confirm_password', '').strip()
        new_2fa = (request.POST.get('two_factor_enabled') == 'on')

        phone_changed = bool(new_phone and new_phone != profile_user.phone_number)
        email_changed = bool(new_email and new_email != profile_user.email)
        password_changed = bool(new_password)
        two_factor_changed = (new_2fa != profile_user.two_factor_enabled)
        security_changed = phone_changed or email_changed or password_changed or two_factor_changed

        if security_changed:
            if not profile_user.is_debug_account and not grace_active:
                sec_otp = request.POST.get('security_otp_code', '').strip()
                otp_valid, otp_msg = verify_phone_otp(profile_user, submitted_code=sec_otp, purpose='SECURITY_CHANGE')
                if not otp_valid:
                    messages.error(request, f"Security verification required: {otp_msg}")
                    return redirect('profile', enrollment_number=profile_user.enrollment_number)
                request.session['security_otp_verified_until'] = (timezone.now() + timedelta(minutes=10)).isoformat()
                grace_active = True

            if password_changed:
                current_password = request.POST.get('current_password', '').strip()
                if not current_password or not profile_user.check_password(current_password):
                    messages.error(request, "Current password is required and must be correct to change your password.")
                    return redirect('profile', enrollment_number=profile_user.enrollment_number)

        if email_changed:
            from django.core.validators import validate_email as django_validate_email
            try:
                django_validate_email(new_email)
            except ValidationError:
                messages.error(request, "Please enter a valid email address.")
                return redirect('profile', enrollment_number=profile_user.enrollment_number)
            if User.objects.filter(email=new_email, is_deleted=False).exclude(pk=profile_user.pk).exists():
                messages.error(request, "This email address is already registered to another active account.")
                return redirect('profile', enrollment_number=profile_user.enrollment_number)

        if phone_changed:
            from accounts.two_factor import validate_phone_number
            try:
                new_phone = validate_phone_number(new_phone)
            except ValidationError as e:
                messages.error(request, e.message)
                return redirect('profile', enrollment_number=profile_user.enrollment_number)

        if password_changed:
            if new_password != confirm_password:
                messages.error(request, "New passwords do not match. Please re-enter.")
                return redirect('profile', enrollment_number=profile_user.enrollment_number)

            try:
                validate_password(new_password, profile_user)
            except ValidationError as e:
                for error in e.messages:
                    messages.error(request, error)
                return redirect('profile', enrollment_number=profile_user.enrollment_number)

        # Profile photo upload with strict validation
        if 'profile_photo' in request.FILES:
            photo = request.FILES['profile_photo']
            if photo.size > 5 * 1024 * 1024:
                messages.error(request, "Profile photo file size exceeds 5MB limit.")
                return redirect('profile', enrollment_number=profile_user.enrollment_number)

            ext = os.path.splitext(photo.name)[1].lower()
            if ext not in ('.jpg', '.jpeg', '.png', '.webp'):
                messages.error(request, "Only JPG, PNG, and WebP image formats are allowed.")
                return redirect('profile', enrollment_number=profile_user.enrollment_number)

            try:
                img = Image.open(photo)
                img.verify()
                photo.seek(0)
                img = Image.open(photo)
                img_format = (img.format or '').lower()
                if img_format not in ('jpeg', 'png', 'webp'):
                    messages.error(request, "Invalid or unsupported image format.")
                    return redirect('profile', enrollment_number=profile_user.enrollment_number)
            except Exception:
                messages.error(request, "Uploaded file is not a valid image.")
                return redirect('profile', enrollment_number=profile_user.enrollment_number)

            from io import BytesIO
            from django.core.files.uploadedfile import InMemoryUploadedFile
            buffer = BytesIO()
            img = img.convert('RGB')
            img.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
            img.save(buffer, format='JPEG', quality=85, optimize=True)
            buffer.seek(0)
            clean_filename = f"{uuid.uuid4().hex}.jpg"
            clean_photo = InMemoryUploadedFile(
                file=buffer,
                field_name='profile_photo',
                name=clean_filename,
                content_type='image/jpeg',
                size=buffer.getbuffer().nbytes,
                charset=None,
            )
            setattr(profile_user, 'profile_photo', clean_photo)
        # Phone number update
        if new_phone:
            norm_phone = normalize_phone_number(new_phone)
            if len(norm_phone) > 15:
                messages.error(request, "Phone number exceeds maximum length of 15 digits.")
                return redirect('profile', enrollment_number=profile_user.enrollment_number)
            profile_user.phone_number = norm_phone
        # Email update
        if new_email:
            profile_user.email = new_email
        # Password update
        if password_changed:
            profile_user.set_password(new_password)
        # Short Bio (up to 500 characters)
        if 'bio' in request.POST:
            profile_user.bio = request.POST.get('bio', '').strip()[:500]
        # Privacy & Security toggles
        profile_user.show_friends_publicly = (request.POST.get('show_friends_publicly') == 'on')
        if 'show_online_status' in request.POST:
            profile_user.hide_online_status = (request.POST.get('show_online_status') != 'on')
        elif 'hide_online_status' in request.POST:
            profile_user.hide_online_status = (request.POST.get('hide_online_status') == 'on')
        profile_user.hide_from_search = (request.POST.get('hide_from_search') == 'on')
        profile_user.hide_profile_photo = (request.POST.get('hide_profile_photo') == 'on')
        profile_user.show_contact_on_profile = (request.POST.get('show_contact_on_profile') == 'on')
        profile_user.dm_read_receipts = (request.POST.get('dm_read_receipts') == 'on')
        profile_user.two_factor_enabled = new_2fa
        profile_user.save()

        if password_changed:
            current_key = request.session.session_key
            for s in Session.objects.filter(expire_date__gt=timezone.now()):
                try:
                    if s.session_key != current_key:
                        data = s.get_decoded()
                        if str(data.get('_auth_user_id')) == str(profile_user.pk):
                            s.delete()
                except Exception:
                    pass
            update_session_auth_hash(request, profile_user)
            enforce_single_session_login(request, profile_user)

        if security_changed:
            request.session['security_otp_verified_until'] = (timezone.now() + timedelta(minutes=10)).isoformat()
            log_audit_event(
                event_type='SECURITY_SETTINGS_UPDATED',
                actor_enrollment=profile_user.enrollment_number,
                description='User updated security credentials/settings',
            )

        messages.success(request, 'Profile and security settings updated successfully.')
        return redirect('profile', enrollment_number=profile_user.enrollment_number)

    is_friend = False
    friend_request_sent = False
    incoming_request = None

    if not is_self:
        is_friend = Friendship.objects.filter(
            Q(user1=request.user, user2=profile_user) |
            Q(user1=profile_user, user2=request.user)
        ).exists()

        if not is_friend:
            friend_request_sent = FriendRequest.objects.filter(
                sender=request.user, receiver=profile_user
            ).exists()
            incoming_request = FriendRequest.objects.filter(
                sender=profile_user, receiver=request.user
            ).first()

    # Friends list visibility (public toggle check)
    can_see_friends = is_self or profile_user.show_friends_publicly or is_moderator
    friends = []
    if can_see_friends:
        friendships = Friendship.objects.filter(
            Q(user1=profile_user) | Q(user2=profile_user)
        ).select_related('user1', 'user2')
        friends = [f.user2 if f.user1 == profile_user else f.user1 for f in friendships]

    # Privacy checks via centralized policy
    can_see_phone = can_view_profile_field(request.user, profile_user, 'phone_number')
    can_see_email = can_view_profile_field(request.user, profile_user, 'email')
    can_see_photo = can_view_profile_field(request.user, profile_user, 'profile_photo')

    # Recent reviews: complaint text is only visible to authorized moderators
    recent_reviews = (
        profile_user.received_reviews
        .select_related('reviewer', 'ride')
        .order_by('-created_at')[:5]
    )

    registered_passkeys = list(PasskeyCredential.objects.filter(user=profile_user)) if is_self else []
    active_platform_sessions = list(profile_user.platform_sessions.all()) if is_self else []
    return render(request, 'accounts/profile.html', {
        'profile_user': profile_user,
        'registered_passkeys': registered_passkeys,
        'active_platform_sessions': active_platform_sessions,
        'is_self': is_self,
        'is_friend': is_friend,
        'can_see_phone': can_see_phone,
        'can_see_email': can_see_email,
        'can_see_photo': can_see_photo,
        'can_see_friends': can_see_friends,
        'friends': friends,
        'is_moderator': is_moderator,
        'friend_request_sent': friend_request_sent,
        'incoming_request': incoming_request,
        'recent_reviews': recent_reviews,
        'grace_active': grace_active,
    })


@login_required
def account_settings_view(request, section=None):
    """Account Settings experience with distinct destinations:
    - Overview (landing page)
    - Personal information
    - Privacy & visibility
    - Security & sign-in
    - Notifications
    """
    profile_user = request.user
    if section is None:
        section = request.GET.get('section', 'personal').strip().lower()
    else:
        section = section.strip().lower()

    if section == 'overview':
        section = 'personal'

    valid_sections = ('personal', 'privacy', 'security', 'notifications')
    if section not in valid_sections:
        section = 'personal'

    # Check session grace window for security changes (honoring recent re-auth or OTP step-up)
    from accounts.utils import is_passkey_step_up_active
    from accounts.demo import is_guest_demo
    grace_active = is_passkey_step_up_active(request, max_age_seconds=1800)

    if request.method == 'POST' and is_guest_demo(request):
        messages.error(request, "Account settings modifications are disabled in Guest Demo Mode.")
        return redirect('account_settings')

    if request.method == 'POST':
        action = request.POST.get('settings_action', section).strip().lower()

        # ----------------------------------------------------
        # 1. PERSONAL INFORMATION ACTION
        # ----------------------------------------------------
        if action == 'personal':
            new_phone = request.POST.get('phone_number', '').strip()
            new_email = request.POST.get('email', '').strip().lower()
            new_bio = request.POST.get('bio', '').strip()[:500]

            phone_changed = bool(new_phone and new_phone != profile_user.phone_number)
            email_changed = bool(new_email and new_email != profile_user.email)

            if phone_changed or email_changed:
                if not profile_user.is_debug_account and not grace_active:
                    sec_otp = request.POST.get('security_otp_code', '').strip()
                    otp_valid, otp_msg = verify_phone_otp(profile_user, submitted_code=sec_otp, purpose='SECURITY_CHANGE')
                    if not otp_valid:
                        messages.error(request, f"Security verification required to update contact details: {otp_msg}")
                        return redirect(f"{reverse('account_settings_section', args=['personal'])}")
                    request.session['security_otp_verified_until'] = (timezone.now() + timedelta(minutes=10)).isoformat()
                    grace_active = True

            if email_changed:
                from django.core.validators import validate_email as django_validate_email
                try:
                    django_validate_email(new_email)
                except ValidationError:
                    messages.error(request, "Please enter a valid email address.")
                    return redirect('account_settings_section', section='personal')
                if User.objects.filter(email=new_email, is_deleted=False).exclude(pk=profile_user.pk).exists():
                    messages.error(request, "This email address is already registered to another active account.")
                    return redirect('account_settings_section', section='personal')
                profile_user.email = new_email

            if phone_changed:
                from accounts.two_factor import validate_phone_number
                try:
                    norm_phone = validate_phone_number(new_phone)
                except ValidationError as e:
                    messages.error(request, e.message)
                    return redirect('account_settings_section', section='personal')
                profile_user.phone_number = norm_phone

            if 'bio' in request.POST:
                profile_user.bio = new_bio

            # Profile photo upload
            if 'profile_photo' in request.FILES:
                photo = request.FILES['profile_photo']
                if photo.size > 5 * 1024 * 1024:
                    messages.error(request, "Profile photo file size exceeds 5MB limit.")
                    return redirect('account_settings_section', section='personal')

                ext = os.path.splitext(photo.name)[1].lower()
                if ext not in ('.jpg', '.jpeg', '.png', '.webp'):
                    messages.error(request, "Only JPG, PNG, and WebP image formats are allowed.")
                    return redirect('account_settings_section', section='personal')

                try:
                    img = Image.open(photo)
                    img.verify()
                    photo.seek(0)
                    img = Image.open(photo)
                    img_format = (img.format or '').lower()
                    if img_format not in ('jpeg', 'png', 'webp'):
                        messages.error(request, "Invalid or unsupported image format.")
                        return redirect('account_settings_section', section='personal')
                except Exception:
                    messages.error(request, "Uploaded file is not a valid image.")
                    return redirect('account_settings_section', section='personal')

                from io import BytesIO
                from django.core.files.uploadedfile import InMemoryUploadedFile
                buffer = BytesIO()
                img = img.convert('RGB')
                img.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
                img.save(buffer, format='JPEG', quality=85, optimize=True)
                buffer.seek(0)
                clean_filename = f"{uuid.uuid4().hex}.jpg"
                clean_photo = InMemoryUploadedFile(
                    file=buffer,
                    field_name='profile_photo',
                    name=clean_filename,
                    content_type='image/jpeg',
                    size=buffer.getbuffer().nbytes,
                    charset=None,
                )
                setattr(profile_user, 'profile_photo', clean_photo)

            profile_user.save()
            messages.success(request, 'Personal details updated successfully.')
            return redirect('account_settings_section', section='personal')

        # ----------------------------------------------------
        # 2. PRIVACY & VISIBILITY ACTION
        # ----------------------------------------------------
        elif action == 'privacy':
            profile_user.show_friends_publicly = (request.POST.get('show_friends_publicly') == 'on')
            if 'show_online_status' in request.POST:
                profile_user.hide_online_status = (request.POST.get('show_online_status') != 'on')
            elif 'hide_online_status' in request.POST:
                profile_user.hide_online_status = (request.POST.get('hide_online_status') == 'on')
            profile_user.hide_from_search = (request.POST.get('hide_from_search') == 'on')
            profile_user.hide_profile_photo = (request.POST.get('hide_profile_photo') == 'on')
            profile_user.show_contact_on_profile = (request.POST.get('show_contact_on_profile') == 'on')
            profile_user.dm_read_receipts = (request.POST.get('dm_read_receipts') == 'on')
            profile_user.save()
            messages.success(request, 'Privacy & visibility preferences saved.')
            return redirect('account_settings_section', section='privacy')

        # ----------------------------------------------------
        # 3. SECURITY & SIGN-IN ACTION
        # ----------------------------------------------------
        elif action == 'security':
            sub_action = request.POST.get('security_action', 'update').strip().lower()

            if sub_action == 'change_password':
                current_password = request.POST.get('current_password', '').strip()
                new_password = request.POST.get('new_password', '').strip()
                confirm_password = request.POST.get('confirm_password', '').strip()

                if not current_password or not profile_user.check_password(current_password):
                    messages.error(request, "Current password is required and must be correct.")
                    return redirect('account_settings_section', section='security')

                if not new_password:
                    messages.error(request, "Please enter a new password.")
                    return redirect('account_settings_section', section='security')

                if new_password != confirm_password:
                    messages.error(request, "New passwords do not match. Please re-enter.")
                    return redirect('account_settings_section', section='security')

                try:
                    validate_password(new_password, profile_user)
                except ValidationError as e:
                    for error in e.messages:
                        messages.error(request, error)
                    return redirect('account_settings_section', section='security')

                if not profile_user.is_debug_account and not grace_active:
                    sec_otp = request.POST.get('security_otp_code', '').strip()
                    otp_valid, otp_msg = verify_phone_otp(profile_user, submitted_code=sec_otp, purpose='SECURITY_CHANGE')
                    if not otp_valid:
                        messages.error(request, f"Security verification required: {otp_msg}")
                        return redirect('account_settings_section', section='security')
                    request.session['security_otp_verified_until'] = (timezone.now() + timedelta(minutes=10)).isoformat()
                    grace_active = True

                profile_user.set_password(new_password)
                profile_user.save()

                current_key = request.session.session_key
                for s in Session.objects.filter(expire_date__gt=timezone.now()):
                    try:
                        if s.session_key != current_key:
                            data = s.get_decoded()
                            if str(data.get('_auth_user_id')) == str(profile_user.pk):
                                s.delete()
                    except Exception:
                        pass
                update_session_auth_hash(request, profile_user)
                enforce_single_session_login(request, profile_user)

                log_audit_event(
                    event_type='SECURITY_SETTINGS_UPDATED',
                    actor_enrollment=profile_user.enrollment_number,
                    description='User updated password in security settings',
                )
                messages.success(request, 'Password changed successfully. Other sessions have been revoked.')
                return redirect('account_settings_section', section='security')

            elif sub_action == 'toggle_2fa':
                new_2fa = (request.POST.get('two_factor_enabled') == 'on')
                if new_2fa != profile_user.two_factor_enabled:
                    if not profile_user.is_debug_account and not grace_active:
                        sec_otp = request.POST.get('security_otp_code', '').strip()
                        otp_valid, otp_msg = verify_phone_otp(profile_user, submitted_code=sec_otp, purpose='SECURITY_CHANGE')
                        if not otp_valid:
                            messages.error(request, f"Security verification required to toggle 2FA: {otp_msg}")
                            return redirect('account_settings_section', section='security')
                        request.session['security_otp_verified_until'] = (timezone.now() + timedelta(minutes=10)).isoformat()
                        grace_active = True

                    profile_user.two_factor_enabled = new_2fa
                    profile_user.save()
                    status_text = "enabled" if new_2fa else "disabled"
                    log_audit_event(
                        event_type='SECURITY_SETTINGS_UPDATED',
                        actor_enrollment=profile_user.enrollment_number,
                        description=f'User {status_text} 2-Factor Authentication',
                    )
                    messages.success(request, f"Two-factor authentication has been {status_text}.")
                return redirect('account_settings_section', section='security')

        # Fallback for unexpected actions
        return redirect('account_settings_section', section=section)

    registered_passkeys = list(PasskeyCredential.objects.filter(user=profile_user))
    active_platform_sessions = list(profile_user.platform_sessions.all())

    return render(request, 'accounts/settings.html', {
        'profile_user': profile_user,
        'user': profile_user,
        'section': section,
        'registered_passkeys': registered_passkeys,
        'passkeys_count': len(registered_passkeys),
        'active_platform_sessions': active_platform_sessions,
        'grace_active': grace_active,
    })


@login_required
def user_search(request):
    """Search for students by enrollment number or name with privacy filtering."""
    from accounts.demo import is_guest_demo
    if is_guest_demo(request):
        messages.error(request, "Access to the student directory is restricted in Guest Demo Mode to protect student privacy.")
        return redirect('dashboard')
    if not can_view_student_directory(request.user):
        messages.error(request, "Access to the student directory requires a verified student account.")
        return redirect('dashboard')
    query = request.GET.get('q', '').strip()
    gender = request.GET.get('gender', '').strip()
    verification = request.GET.get('verification', '').strip()
    branch = request.GET.get('branch', '').strip().upper()

    # Base queryset: active students
    if getattr(settings, 'EARLY_LAUNCH_MODE', False) or verification == 'unverified' or verification == 'all':
        students_qs = User.objects.filter(is_deleted=False, is_active=True).exclude(pk=request.user.pk)
    else:
        students_qs = User.objects.filter(verified=True, is_deleted=False, is_active=True).exclude(pk=request.user.pk)

    if verification == 'verified':
        students_qs = students_qs.filter(verified=True)
    elif verification == 'unverified':
        students_qs = students_qs.filter(verified=False)

    if gender in ['M', 'F']:
        students_qs = students_qs.filter(gender=gender)

    if branch and branch != 'ALL':
        students_qs = students_qs.filter(
            Q(branch__iexact=branch) | Q(enrollment_number__icontains=branch)
        )

    if not (request.user.is_staff or request.user.is_superuser):
        students_qs = students_qs.filter(hide_from_search=False)

    if query:
        students_qs = students_qs.filter(
            Q(enrollment_number__icontains=query) |
            Q(first_name__icontains=query) |
            Q(last_name__icontains=query) |
            Q(branch__icontains=query)
        ).annotate(
            _search_priority=Case(
                When(first_name__istartswith=query, then=0),
                When(first_name__icontains=query, then=1),
                default=2,
                output_field=IntegerField(),
            )
        ).order_by('_search_priority', 'enrollment_number')
    else:
        students_qs = students_qs.order_by('enrollment_number')

    students_qs = students_qs[:100]

    # Map friendships and friend requests
    user_friends = set(
        Friendship.objects.filter(Q(user1=request.user) | Q(user2=request.user))
        .values_list('user1_id', 'user2_id')
    )
    friend_ids = {u2 if u1 == request.user.pk else u1 for u1, u2 in user_friends}

    sent_request_ids = set(
        FriendRequest.objects.filter(sender=request.user).values_list('receiver_id', flat=True)
    )
    incoming_requests_map = dict(
        FriendRequest.objects.filter(receiver=request.user).values_list('sender_id', 'id')
    )

    student_list = []
    for s in students_qs:
        student_list.append({
            'student': s,
            'is_friend': s.pk in friend_ids,
            'request_sent': s.pk in sent_request_ids,
            'incoming_request_id': incoming_requests_map.get(s.pk),
        })

    # Group students by enrollment year first, then branch of study
    # 1. First group: current user's year & branch
    # 2. Other branches in current user's year (lexicographically)
    # 3. Other years lexicographically, each with branches lexicographically
    my_year = request.user.joining_year
    if not my_year:
        year_str = (request.user.enrollment_number or '')[:4]
        my_year = int(year_str) if year_str.isdigit() else 2024
    my_branch = (request.user.branch or ((request.user.enrollment_number or '')[5:8] if len(request.user.enrollment_number or '') >= 8 else '')).upper().strip()

    from collections import defaultdict
    year_branch_map = defaultdict(lambda: defaultdict(list))

    for item in student_list:
        s = item['student']
        s_year = s.joining_year
        if not s_year:
            s_year_str = (s.enrollment_number or '')[:4]
            s_year = int(s_year_str) if s_year_str.isdigit() else 0
        s_branch = (s.branch or ((s.enrollment_number or '')[5:8] if len(s.enrollment_number or '') >= 8 else 'OTHER')).upper().strip()
        year_branch_map[s_year][s_branch].append(item)

    all_years = list(year_branch_map.keys())
    other_years = sorted([y for y in all_years if y != my_year], key=lambda y: str(y))
    ordered_years = ([my_year] if my_year in year_branch_map else []) + other_years

    year_groups = []
    flattened_ordered_list = []

    for y in ordered_years:
        branches_dict = year_branch_map[y]
        all_branches = list(branches_dict.keys())

        if y == my_year:
            other_branches = sorted([b for b in all_branches if b != my_branch])
            ordered_branches = ([my_branch] if my_branch in branches_dict else []) + other_branches
        else:
            ordered_branches = sorted(all_branches)

        branch_list = []
        for b in ordered_branches:
            stus = branches_dict[b]
            is_my_group = (y == my_year and b == my_branch)
            branch_info = {
                'branch': b,
                'is_my_branch': (b == my_branch),
                'is_my_group': is_my_group,
                'students': stus,
                'count': len(stus),
            }
            branch_list.append(branch_info)
            flattened_ordered_list.extend(stus)

        year_groups.append({
            'year': y,
            'is_my_year': (y == my_year),
            'branches': branch_list,
            'total_students': sum(len(b['students']) for b in branch_list),
        })

    standard_branches = ['CSE', 'ECE', 'EE', 'ME', 'CIV', 'CHE', 'MME', 'IT']
    db_branches = [b.upper() for b in User.objects.filter(is_active=True).values_list('branch', flat=True) if b]
    available_branches = sorted(list(set(standard_branches + db_branches)))

    context = {
        'query': query,
        'gender_filter': gender,
        'verification_filter': verification,
        'branch_filter': branch,
        'available_branches': available_branches,
        'student_list': flattened_ordered_list,
        'year_groups': year_groups,
        'total_count': len(flattened_ordered_list),
        'my_year': my_year,
        'my_branch': my_branch,
    }
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return render(request, 'accounts/partials/user_search_results.html', context)
    return render(request, 'accounts/user_search.html', context)


@login_required
@verified_student_required
@require_POST
def unfriend_user(request, enrollment_number):
    """Remove a connection between friends."""
    target_user = get_object_or_404(User, enrollment_number=enrollment_number.strip().upper())
    with transaction.atomic():
        deleted, _ = Friendship.objects.filter(
            Q(user1=request.user, user2=target_user) |
            Q(user1=target_user, user2=request.user)
        ).delete()
        if deleted:
            def _broadcast_unfriend():
                try:
                    from channels.layers import get_channel_layer
                    from asgiref.sync import async_to_sync
                    channel_layer = get_channel_layer()
                    if channel_layer:
                        u1_id, u2_id = sorted([request.user.pk, target_user.pk])
                        async_to_sync(channel_layer.group_send)(
                            f'direct_chat_{u1_id}_{u2_id}',
                            {
                                'type': 'chat.unfriended',
                                'message': 'Friendship connection ended.',
                            }
                        )
                except Exception:
                    pass
            transaction.on_commit(_broadcast_unfriend)
            messages.info(request, f'Removed {target_user.enrollment_number} from your friends.')
    return redirect('profile', enrollment_number=target_user.enrollment_number)


@login_required
@verified_student_required
def direct_chat_view(request, enrollment_number):
    """1-on-1 chat room between students."""
    friend = get_object_or_404(User, enrollment_number=enrollment_number.strip().upper())
    if friend == request.user:
        messages.warning(request, "You cannot chat with yourself.")
        return redirect('dashboard')

    is_friend = Friendship.objects.filter(
        Q(user1=request.user, user2=friend) | Q(user1=friend, user2=request.user)
    ).exists()

    read_only = not friend.is_active or getattr(friend, 'is_deleted', False)

    if request.method == 'POST':
        is_ajax = (
            request.headers.get('x-requested-with') == 'XMLHttpRequest'
            or 'application/json' in request.headers.get('accept', '')
            or request.content_type == 'application/json'
        )

        if not is_friend:
            if is_ajax:
                return JsonResponse({'status': 'error', 'error': 'Direct messages can only be sent to confirmed friends.'}, status=403)
            messages.error(request, "Direct messages can only be sent to confirmed friends.")
            return redirect('profile', enrollment_number=friend.enrollment_number)

        if read_only:
            if is_ajax:
                return JsonResponse({'status': 'error', 'error': 'This user account is inactive. Conversation is read-only.'}, status=403)
            messages.error(request, "This user account is inactive. Conversation is read-only.")
            return redirect('direct_chat', enrollment_number=friend.enrollment_number)

        content = request.POST.get('content', '').strip()
        if not content:
            if is_ajax:
                return JsonResponse({'status': 'error', 'error': 'Message content cannot be empty.'}, status=400)
            return redirect('direct_chat', enrollment_number=friend.enrollment_number)

        # Server-side deduplication against rapid duplicate submissions (e.g. within 12 seconds)
        recent_dup = DirectMessage.objects.filter(
            sender=request.user,
            recipient=friend,
            content=content[:2000],
            created_at__gte=timezone.now() - timedelta(seconds=12)
        ).first()
        if recent_dup:
            if is_ajax:
                return JsonResponse({
                    'status': 'success',
                    'message_id': recent_dup.id,
                    'content': recent_dup.content,
                    'timestamp': date_filter(timezone.localtime(recent_dup.created_at), 'M j, H:i'),
                    'is_duplicate': True,
                })
            return redirect('direct_chat', enrollment_number=friend.enrollment_number)

        msg = DirectMessage.objects.create(
            sender=request.user,
            recipient=friend,
            content=content[:2000],
        )
        def _broadcast_dm():
            try:
                from channels.layers import get_channel_layer
                from asgiref.sync import async_to_sync
                channel_layer = get_channel_layer()
                if channel_layer:
                    u1_id, u2_id = sorted([request.user.pk, friend.pk])
                    async_to_sync(channel_layer.group_send)(
                        f'direct_chat_{u1_id}_{u2_id}',
                        {
                            'type': 'chat.direct_message',
                            'message_id': msg.id,
                            'sender': request.user.enrollment_number,
                            'content': msg.content,
                            'timestamp': date_filter(timezone.localtime(msg.created_at), 'M j, H:i'),
                        }
                    )
                    async_to_sync(channel_layer.group_send)(
                        f'user_notifications_{friend.pk}',
                        {
                            'type': 'chat.notification',
                            'message_id': msg.id,
                            'tag': f'dm-msg-{msg.id}',
                            'sender': request.user.enrollment_number,
                            'sender_name': request.user.get_full_name() or request.user.enrollment_number,
                            'sender_avatar': request.user.profile_photo.url if request.user.profile_photo else '',
                            'content': msg.content[:120],
                            'url': f'/messages/{request.user.enrollment_number}/',
                            'timestamp': timezone.localtime(msg.created_at).strftime('%H:%M'),
                        }
                    )
                # Background Native Web Push delivery to recipient
                try:
                    from accounts.notifications import dispatch_web_push
                    dm_push_payload = {
                        'title': f'Message from {request.user.get_full_name() or request.user.enrollment_number}',
                        'body': msg.content[:150],
                        'url': f'/messages/{request.user.enrollment_number}/',
                        'icon': request.user.profile_photo.url if request.user.profile_photo else '/static/img/pwa/icon-192x192.png',
                        'badge': '/static/img/pwa/icon-192x192.png',
                        'tag': f'dm-msg-{msg.id}',
                        'category': 'direct_message',
                    }
                    dispatch_web_push(friend.pk, dm_push_payload)
                except Exception:
                    pass
            except Exception:
                pass
        transaction.on_commit(_broadcast_dm)
        if is_ajax:
            return JsonResponse({
                'status': 'success',
                'message_id': msg.id,
                'content': msg.content,
                'timestamp': date_filter(timezone.localtime(msg.created_at), 'M j, H:i'),
            })
        return redirect('direct_chat', enrollment_number=friend.enrollment_number)

    # Mark unread messages from this friend as read
    now = timezone.now()
    DirectMessage.objects.filter(
        sender=friend,
        recipient=request.user,
        is_read=False,
    ).update(is_read=True, read_at=now)

    # Load recent conversation history (last 100 messages)
    chat_messages = list(
        DirectMessage.objects
        .filter(
            (Q(sender=request.user, recipient=friend) | Q(sender=friend, recipient=request.user))
        )
        .order_by('-created_at')[:100]
    )
    chat_messages.reverse()

    return render(request, 'accounts/friend_chat.html', {
        'friend': friend,
        'chat_messages': chat_messages,
        'is_friend': is_friend,
        'read_only': read_only,
    })


@login_required
@verified_student_required
@rate_limit(key_prefix='dm_report', limit=5, period_seconds=300)
@require_POST
def report_direct_chat_view(request, enrollment_number):
    """File a formal conduct report against a direct messaging partner.

    Captures an optional evidentiary transcript snapshot for the selected
    timeframe: 15_MINUTES, 1_HOUR, 1_DAY, or LIFETIME.
    """
    reported_user = get_object_or_404(User, enrollment_number=enrollment_number.strip().upper())
    if reported_user == request.user:
        messages.error(request, "You cannot file a report against yourself.")
        return redirect('dashboard')

    if DirectMessageReport.objects.filter(
        reporter=request.user,
        reported_user=reported_user,
        created_at__gte=timezone.now() - timedelta(minutes=10),
    ).exists():
        messages.warning(request, "A report against this student was already submitted recently. Please wait before submitting another.")
        return redirect('direct_chat', enrollment_number=reported_user.enrollment_number)

    reason_category = request.POST.get('reason_category', '').strip()
    valid_categories = [c[0] for c in DirectMessageReport.CATEGORY_CHOICES]
    if reason_category not in valid_categories:
        messages.error(request, "Please select a valid report reason category.")
        return redirect('direct_chat', enrollment_number=reported_user.enrollment_number)

    statement = request.POST.get('statement', '').strip()
    share_transcript = request.POST.get('share_transcript') in ('1', 'true', 'on', True)
    transcript_timeframe = request.POST.get('transcript_timeframe', '').strip()
    valid_timeframes = [t[0] for t in DirectMessageReport.TIMEFRAME_CHOICES]

    transcript_snapshot = ''
    transcript_count = 0

    if share_transcript:
        if transcript_timeframe not in valid_timeframes:
            transcript_timeframe = '1_HOUR'

        now = timezone.now()
        qs = DirectMessage.objects.filter(
            (Q(sender=request.user, recipient=reported_user) | Q(sender=reported_user, recipient=request.user))
        )

        if transcript_timeframe == '15_MINUTES':
            cutoff = now - timedelta(minutes=15)
            qs = qs.filter(created_at__gte=cutoff)
        elif transcript_timeframe == '1_HOUR':
            cutoff = now - timedelta(hours=1)
            qs = qs.filter(created_at__gte=cutoff)
        elif transcript_timeframe == '1_DAY':
            cutoff = now - timedelta(days=1)
            qs = qs.filter(created_at__gte=cutoff)
        # LIFETIME: all messages

        messages_list = list(qs.order_by('created_at'))
        transcript_count = len(messages_list)

        lines = [
            "=== DIRECT MESSAGE TRANSCRIPT EVIDENCE ===",
            "Reference: PENDING",
            f"Reporter: {request.user.enrollment_number} ({request.user.get_full_name() or 'N/A'})",
            f"Reported User: {reported_user.enrollment_number} ({reported_user.get_full_name() or 'N/A'})",
            f"Timeframe: {dict(DirectMessageReport.TIMEFRAME_CHOICES).get(transcript_timeframe, transcript_timeframe)}",
            f"Captured At: {timezone.localtime(now).strftime('%Y-%m-%d %H:%M:%S %Z')}",
            f"Message Count: {transcript_count}",
            "==========================================",
            ""
        ]
        for m in messages_list:
            sender_name = m.sender.get_full_name() or m.sender.enrollment_number
            ts = timezone.localtime(m.created_at).strftime('%Y-%m-%d %H:%M:%S')
            lines.append(f"[{ts}] {sender_name} ({m.sender.enrollment_number}): {m.content}")

        transcript_snapshot = "\n".join(lines)
    else:
        transcript_timeframe = ''

    ref_id = f"DMR-{uuid.uuid4().hex[:10].upper()}"
    if transcript_snapshot:
        transcript_snapshot = transcript_snapshot.replace("Reference: PENDING", f"Reference: {ref_id}")

    report = DirectMessageReport.objects.create(
        reference_id=ref_id,
        reporter=request.user,
        reported_user=reported_user,
        reason_category=reason_category,
        statement=statement,
        share_transcript=share_transcript,
        transcript_timeframe=transcript_timeframe,
        transcript_snapshot=transcript_snapshot,
        transcript_message_count=transcript_count,
    )

    from django.db.models import F
    User.objects.filter(id=reported_user.id).update(
        behavior_reports=F('behavior_reports') + 1
    )

    log_audit_event(
        event_type='DM_REPORT_FILED',
        actor_enrollment=request.user.enrollment_number,
        target_id=reported_user.enrollment_number,
        description=f"Filed DM report {ref_id} ({reason_category}, transcript_shared={share_transcript}, messages={transcript_count})",
    )

    try:
        from campus.operations import dispatch_proctorial_escalation_email
        dispatch_proctorial_escalation_email(report)
    except Exception:
        pass

    messages.success(
        request,
        f"Your report ({ref_id}) has been submitted securely to campus moderators. Thank you for helping keep our community safe."
    )
    return redirect('direct_chat', enrollment_number=reported_user.enrollment_number)


def get_user_recent_conversations(user, limit=None, include_empty=False):
    """Retrieve friend conversations with latest snippet and unread badges."""
    friendships = Friendship.objects.filter(
        Q(user1=user) | Q(user2=user)
    ).select_related('user1', 'user2')
    friends_list = [f.user2 if f.user1 == user else f.user1 for f in friendships]
    friend_ids = {f.pk for f in friends_list}

    # Include former friends with chat history
    dm_sent_to = set(DirectMessage.objects.filter(sender=user).values_list('recipient_id', flat=True))
    dm_rcvd_from = set(DirectMessage.objects.filter(recipient=user).values_list('sender_id', flat=True))
    all_chat_partner_ids = friend_ids | dm_sent_to | dm_rcvd_from
    if not all_chat_partner_ids:
        return [], 0

    all_chat_users = User.objects.filter(pk__in=all_chat_partner_ids).distinct()

    # Batch-fetch unread counts across all senders (1 query)
    unread_counts = dict(
        DirectMessage.objects
        .filter(recipient=user, is_read=False)
        .values('sender_id')
        .annotate(cnt=Count('id'))
        .values_list('sender_id', 'cnt')
    )
    total_unread = sum(unread_counts.values())

    # Batch-fetch latest message IDs across all chat partners (1 query + 1 fetch)
    latest_msg_subquery = (
        DirectMessage.objects
        .filter(
            Q(sender=user, recipient=OuterRef('pk')) |
            Q(sender=OuterRef('pk'), recipient=user)
        )
        .order_by('-created_at')
        .values('id')[:1]
    )

    user_latest_ids = {
        user_pk: msg_id
        for user_pk, msg_id in all_chat_users.annotate(
            latest_msg_id=Subquery(latest_msg_subquery)
        ).values_list('pk', 'latest_msg_id')
        if msg_id
    }

    latest_messages = {
        m.pk: m
        for m in DirectMessage.objects.filter(pk__in=user_latest_ids.values()).select_related('sender', 'recipient')
    }

    conversations = []
    for friend in all_chat_users:
        latest = latest_messages.get(user_latest_ids.get(friend.pk))
        if include_empty or latest or unread_counts.get(friend.pk, 0) > 0:
            conversations.append({
                'friend': friend,
                'latest_message': latest,
                'unread_count': unread_counts.get(friend.pk, 0),
            })

    conversations.sort(
        key=lambda c: c['latest_message'].created_at if c['latest_message'] else timezone.now() - timezone.timedelta(days=3650),
        reverse=True
    )

    if limit:
        conversations = conversations[:limit]

    return conversations, total_unread


@login_required
@verified_student_required
def messages_inbox(request):
    """Overview of all friend conversations with latest snippet and unread badges."""
    conversations, _ = get_user_recent_conversations(request.user, limit=None, include_empty=True)
    return render(request, 'accounts/messages_inbox.html', {
        'conversations': conversations,
    })


# ---------------------------------------------------------------------------
# Admin: Applications
# ---------------------------------------------------------------------------

@login_required
@user_passes_test(_is_superuser)
def application_list(request):
    """List all pending (unapproved) applications with temporary user upgrade indicators."""
    applications = list(AccountApplication.objects.filter(approved=False))
    unverified_enrollments = set(
        User.objects.filter(
            enrollment_number__in=[a.enrollment_number for a in applications],
            verified=False,
        ).values_list('enrollment_number', flat=True)
    )
    for app in applications:
        app.is_temp_upgrade = app.enrollment_number in unverified_enrollments

    return render(request, 'accounts/application_list.html', {
        'applications': applications,
    })


@require_POST
@login_required
@user_passes_test(_is_superuser)
def approve_application(request, application_id):
    """
    POST only. Creates a verified User from the application, sends a
    notification email, and removes the application from the queue.
    """
    from accounts.utils import check_step_up_or_recent_auth
    if not check_step_up_or_recent_auth(request):
        if getattr(request, 'htmx', False):
            import json
            response = HttpResponse(status=403)
            response['HX-Trigger'] = json.dumps({'stepUpRequired': True})
            return response
        messages.error(request, "Privileged session expired. Please re-authenticate before approving applications.")
        return redirect('application_list')

    with transaction.atomic():
        from accounts.utils import is_test_environment
        application = get_object_or_404(AccountApplication, id=application_id, approved=False)
        is_distinct_permanent = (
            not is_test_environment()
            and 'permanent' in connections
            and connections['permanent'].settings_dict.get('NAME') != connections['default'].settings_dict.get('NAME')
        )
        if application.enrollment_number == 'GUEST_DEMO':
            messages.error(request, "Cannot approve applications for GUEST_DEMO. The application is invalid and has been purged.")
            application.delete()
            if is_distinct_permanent:
                try:
                    AccountApplication.objects.using('permanent').filter(enrollment_number='GUEST_DEMO').delete()
                except Exception:
                    pass
            return redirect('application_list')

        parts = application.full_name.strip().split() if application.full_name else []
        first_name = parts[0][:150] if parts else ''
        last_name = ' '.join(parts[1:])[:150] if len(parts) > 1 else ''

        existing_user = User.objects.filter(enrollment_number=application.enrollment_number, is_deleted=False).first()
        if existing_user:
            if existing_user.verified:
                application.delete()
                if is_distinct_permanent:
                    try:
                        AccountApplication.objects.using('permanent').filter(enrollment_number=application.enrollment_number).delete()
                    except Exception:
                        pass
                messages.warning(request, 'A verified user with that enrollment number already exists.')
                if request.htmx:
                    return HttpResponse('')
                return redirect('application_list')
            else:
                # Upgrade untrusted early-launch user to verified!
                existing_user.verified = True
                if application.password:
                    existing_user.password = application.password
                if application.phone_number:
                    existing_user.phone_number = application.phone_number
                if application.email:
                    existing_user.email = application.email
                if first_name:
                    existing_user.first_name = first_name
                if last_name:
                    existing_user.last_name = last_name
                if application.gender:
                    existing_user.gender = application.gender
                existing_user.save()
                user = existing_user
        else:
            from accounts.utils import release_deleted_user_identifiers
            release_deleted_user_identifiers(enrollment=application.enrollment_number, email=application.email)
            user = User.objects.create(
                enrollment_number=application.enrollment_number,
                username=application.enrollment_number,
                first_name=first_name,
                last_name=last_name,
                email=application.email,
                phone_number=application.phone_number,
                gender=application.gender,
                password=application.password,   # already hashed
                verified=True,
            )

        application.delete()

        # Mirror approved user to permanent DB ONLY if running live with an isolated secondary temporary DB
        is_distinct_permanent = (
            not is_test_environment()
            and 'permanent' in connections
            and connections['permanent'].settings_dict.get('NAME') != connections['default'].settings_dict.get('NAME')
        )
        if is_distinct_permanent:
            try:
                User.objects.using('permanent').update_or_create(
                    enrollment_number=user.enrollment_number,
                    defaults={
                        'username': user.enrollment_number,
                        'first_name': user.first_name,
                        'last_name': user.last_name,
                        'email': user.email,
                        'phone_number': user.phone_number,
                        'gender': user.gender,
                        'password': user.password,
                        'bio': getattr(user, 'bio', ''),
                        'profile_photo': user.profile_photo.name if getattr(user, 'profile_photo', None) else '',
                        'verified': True,
                        'is_active': True,
                    }
                )
                AccountApplication.objects.using('permanent').filter(enrollment_number=user.enrollment_number).delete()
            except Exception as e:
                logger.warning("Could not sync approved user to permanent DB: %s", e)

        # Also sync to temp_early_access if running live with permanent as default DB
        if not is_test_environment() and 'temp_early_access' in connections:
            try:
                temp_u = User.objects.using('temp_early_access').filter(enrollment_number=user.enrollment_number).first()
                if temp_u:
                    temp_u.verified = True
                    temp_u.save(update_fields=['verified'])
                AccountApplication.objects.using('temp_early_access').filter(enrollment_number=user.enrollment_number).delete()
            except Exception as e:
                logger.warning("Could not sync approved user to temp DB: %s", e)

        log_audit_event(
            event_type='APP_APPROVED',
            actor_enrollment=request.user.enrollment_number,
            description=f'Application approved and elevated to verified status for {user.enrollment_number}',
            target_id=user.enrollment_number,
        )

    # Send approval email asynchronously (prevents SMTP relay timeouts from blocking the admin UI)
    def _send_approval_email():
        try:
            send_mail(
                subject='Campus Nexus — Your Account Has Been Approved & Verified',
                message=(
                    f'Hi {user.first_name},\n\n'
                    f'Your application for permanent student ID verification ({user.enrollment_number}) '
                    f'has been approved by campus administrators.\n\n'
                    f'Your profile has been elevated to permanent, verified status with full student privileges.\n\n'
                    f'You can continue using Campus Nexus at https://dev.campus-nexus.online/\n\n'
                    f'— The Campus Nexus Team, NIT Srinagar'
                ),
                from_email=None,   # uses DEFAULT_FROM_EMAIL
                recipient_list=[user.email] if user.email else [],
                fail_silently=True,
            )
        except Exception:
            pass
    threading.Thread(target=_send_approval_email, daemon=True).start()

    try:
        from channels.layers import get_channel_layer
        from asgiref.sync import async_to_sync
        layer = get_channel_layer()
        if layer:
            async_to_sync(layer.group_send)(
                'staff_applications',
                {
                    'type': 'application_status_changed',
                    'id': application_id,
                    'status': 'APPROVED',
                    'actor': request.user.enrollment_number,
                }
            )
    except Exception:
        pass

    if request.htmx:
        return HttpResponse('')

    messages.success(request, f'Account approved and elevated to verified status for {user.enrollment_number}.')
    return redirect('application_list')


@require_POST
@login_required
@user_passes_test(_is_superuser)
def reject_application(request, application_id):
    """
    POST only. Safely rejects and discards a pending student application,
    freeing the enrollment number for correction/resubmission.
    """
    from accounts.utils import check_step_up_or_recent_auth
    if not check_step_up_or_recent_auth(request):
        if getattr(request, 'htmx', False):
            import json
            response = HttpResponse(status=403)
            response['HX-Trigger'] = json.dumps({'stepUpRequired': True})
            return response
        messages.error(request, "Privileged session expired. Please re-authenticate before rejecting applications.")
        return redirect('application_list')

    REJECTION_CHOICES = {
        'DETAILS_MISMATCH': 'Student profile details (name, branch, or year) do not match institute academic roster',
        'UNREADABLE_DOCUMENTS': 'Submitted student credentials or ID documentation could not be verified',
        'CONTACT_UNVERIFIABLE': 'Unable to verify provided phone number or student email address',
        'DUPLICATE_APPLICATION': 'Duplicate application detected or previous verified record already active',
    }
    choice = request.POST.get('rejection_reason_choice', '').strip()
    custom_reason = request.POST.get('rejection_reason_custom', '').strip()

    if choice == 'CUSTOM' or not choice:
        final_reason = custom_reason or 'Verification criteria not met upon review.'
    else:
        predefined = REJECTION_CHOICES.get(choice, choice)
        final_reason = f"{predefined}. Additional notes: {custom_reason}" if custom_reason else predefined

    with transaction.atomic():
        application = get_object_or_404(AccountApplication, id=application_id, approved=False)
        enrollment = application.enrollment_number
        applicant_name = application.full_name
        applicant_email = application.email
        application.delete()
        from accounts.utils import is_test_environment
        is_distinct_permanent = (
            not is_test_environment()
            and 'permanent' in connections
            and connections['permanent'].settings_dict.get('NAME') != connections['default'].settings_dict.get('NAME')
        )
        if is_distinct_permanent:
            try:
                AccountApplication.objects.using('permanent').filter(enrollment_number=enrollment).delete()
            except Exception:
                pass
        log_audit_event(
            event_type='APP_REJECTED',
            actor_enrollment=request.user.enrollment_number,
            description=f'Application rejected for {enrollment}. Reason: {final_reason}',
            target_id=enrollment,
        )

    # Dispatch rejection notification email asynchronously
    def _send_rejection_email():
        try:
            send_mail(
                subject='Campus Nexus — Verification Application Status Update',
                message=(
                    f'Hi {applicant_name},\n\n'
                    f'Your application for permanent student ID verification ({enrollment}) '
                    f'could not be approved at this time.\n\n'
                    f'Reason Specified by Administrator:\n'
                    f'------------------------------------------------------------\n'
                    f'{final_reason}\n'
                    f'------------------------------------------------------------\n\n'
                    f'Next Steps:\n'
                    f'• You may submit a corrected application at https://dev.campus-nexus.online/apply/\n'
                    f'• For inquiries or to clarify your credentials, please contact asaiyed_2024BCSE065@nitsri.ac.in.\n\n'
                    f'— The Campus Nexus Team, NIT Srinagar'
                ),
                from_email=None,
                recipient_list=[applicant_email] if applicant_email else [],
                fail_silently=True,
            )
        except Exception:
            pass
    if is_test_environment():
        _send_rejection_email()
    else:
        threading.Thread(target=_send_rejection_email, daemon=True).start()

    try:
        from channels.layers import get_channel_layer
        from asgiref.sync import async_to_sync
        layer = get_channel_layer()
        if layer:
            async_to_sync(layer.group_send)(
                'staff_applications',
                {
                    'type': 'application_status_changed',
                    'id': application_id,
                    'status': 'REJECTED',
                    'actor': request.user.enrollment_number,
                }
            )
    except Exception:
        pass

    if request.htmx:
        return HttpResponse('')

    messages.info(request, f'Application for {enrollment} was rejected. Reason: {final_reason}. Rejection email dispatched.')
    return redirect('application_list')


# ---------------------------------------------------------------------------
# Admin: Analytics
# ---------------------------------------------------------------------------

@login_required
@user_passes_test(_is_superuser)
def admin_analytics(request):
    """Superuser analytics dashboard."""
    from datetime import timedelta
    from django.utils import timezone

    now = timezone.now()
    week_ago = now - timedelta(days=7)

    ride_stats = RideRequest.objects.aggregate(
        total=Count('id'),
        open=Count('id', filter=Q(status='OPEN')),
        full=Count('id', filter=Q(status='FULL')),
        completed=Count('id', filter=Q(status='COMPLETED')),
        recent=Count('id', filter=Q(created_at__gte=week_ago)),
    )

    user_stats = User.objects.aggregate(
        total=Count('id'),
        verified=Count('id', filter=Q(verified=True)),
    )

    pending_count = AccountApplication.objects.filter(approved=False).count()

    popular_routes = (
        RideRequest.objects
        .values('route')
        .annotate(count=Count('id'))
        .order_by('-count')[:5]
    )
    route_label = dict(RideRequest.ROUTE_CHOICES)
    for r in popular_routes:
        r['label'] = route_label.get(r['route'], r['route'])

    top_users = (
        User.objects
        .filter(verified=True)
        .order_by('-rides_completed')[:10]
    )

    flagged_users = (
        User.objects
        .filter(behavior_reports__gt=0)
        .order_by('-behavior_reports')[:10]
    )

    return render(request, 'accounts/admin_analytics.html', {
        'ride_stats': ride_stats,
        'user_stats': user_stats,
        'pending_count': pending_count,
        'popular_routes': popular_routes,
        'top_users': top_users,
        'flagged_users': flagged_users,
    })


# ---------------------------------------------------------------------------
# Social: Friends
# ---------------------------------------------------------------------------

@require_POST
@login_required
@verified_student_required
def send_friend_request(request, enrollment_number):
    target = get_object_or_404(
        User,
        enrollment_number=enrollment_number.strip().upper(),
    )

    from coordinate.policies import is_verified_student
    if not target.is_active or getattr(target, 'is_deleted', False) or not is_verified_student(target):
        messages.error(request, "This student account is not available for friend connections.")
        return redirect('user_search')

    if target == request.user:
        messages.error(request, "You can't send a friend request to yourself.")
        return redirect('profile', enrollment_number=enrollment_number)

    already_friends = Friendship.objects.filter(
        Q(user1=request.user, user2=target) |
        Q(user1=target, user2=request.user)
    ).exists()

    if already_friends:
        messages.info(request, 'You are already friends.')
        return redirect('profile', enrollment_number=enrollment_number)

    reciprocal = FriendRequest.objects.filter(sender=target, receiver=request.user).first()
    if reciprocal:
        try:
            with transaction.atomic():
                Friendship.objects.create(user1=request.user, user2=target)
                FriendRequest.objects.filter(
                    Q(sender=request.user, receiver=target) | Q(sender=target, receiver=request.user)
                ).delete()
            sender_name = request.user.get_full_name() or request.user.enrollment_number
            send_user_notification(
                user_id=target.id,
                title='Friend Request Accepted',
                content=f'{sender_name} accepted your friend request! You can now send direct messages.',
                url=f'/messages/{request.user.enrollment_number}/',
                category='friend_accepted',
                sender_user=request.user,
                badge='Friend Request Accepted',
                badge_class='bg-success-subtle text-success border border-success-subtle',
                icon='bi-person-check-fill',
                tag=f'fr-acc-{request.user.id}-{target.id}',
                notif_id=f'fr_acc_{request.user.id}_{target.id}',
            )
            messages.success(request, f'You are now friends with {enrollment_number}.')
            return redirect('profile', enrollment_number=enrollment_number)
        except IntegrityError:
            FriendRequest.objects.filter(
                Q(sender=request.user, receiver=target) | Q(sender=target, receiver=request.user)
            ).delete()
            messages.info(request, 'Friendship already exists.')
            return redirect('profile', enrollment_number=enrollment_number)

    fr, created = FriendRequest.objects.get_or_create(sender=request.user, receiver=target)
    if created:
        sender_name = request.user.get_full_name() or request.user.enrollment_number
        send_user_notification(
            user_id=target.id,
            title='New Connection Request',
            content=f'{sender_name} sent you a campus friend request.',
            url=f'/profile/{request.user.enrollment_number}/',
            category='friend_request',
            sender_user=request.user,
            badge='Connection Request',
            badge_class='bg-info-subtle text-info border border-info-subtle',
            icon='bi-person-plus-fill',
            tag=f'fr-{fr.id}',
            notif_id=f'fr_{fr.id}',
        )
    messages.success(request, f'Friend request sent to {enrollment_number}.')
    return redirect('profile', enrollment_number=enrollment_number)


def _redirect_after_friend_action(request, target_user=None):
    """Safely redirect to referer if within domain, or current user's profile, or dashboard."""
    referer = request.META.get('HTTP_REFERER')
    if referer:
        from urllib.parse import urlparse
        parsed = urlparse(referer)
        host = request.get_host().split(':')[0].lower()
        referer_host = (parsed.netloc or '').split(':')[0].lower()
        if not referer_host or referer_host == host or referer_host.endswith('.' + host):
            return redirect(referer)
    if request.user and getattr(request.user, 'enrollment_number', None):
        return redirect('profile', enrollment_number=request.user.enrollment_number)
    if target_user and getattr(target_user, 'enrollment_number', None):
        return redirect('profile', enrollment_number=target_user.enrollment_number)
    return redirect('dashboard')


@require_POST
@login_required
@verified_student_required
def accept_friend_request(request, request_id):
    """Accept an incoming friend request by request ID, sender user ID, or enrollment number.
    Gracefully handles already-accepted, duplicate, or stale requests without throwing 404.
    """
    int_id = None
    try:
        int_id = int(request_id)
    except (ValueError, TypeError):
        pass

    friend_request = None
    if int_id is not None:
        # 1. Direct FriendRequest primary key where request.user is receiver
        friend_request = FriendRequest.objects.filter(id=int_id, receiver=request.user).select_related('sender', 'receiver').first()
        # 2. Match by sender User ID where request.user is receiver
        if not friend_request:
            friend_request = FriendRequest.objects.filter(sender_id=int_id, receiver=request.user).select_related('sender', 'receiver').first()

    # 3. Match by sender enrollment number (e.g. string '2024BCSE037') strictly where request.user is receiver
    if not friend_request:
        friend_request = FriendRequest.objects.filter(
            sender__enrollment_number__iexact=str(request_id),
            receiver=request.user,
        ).select_related('sender', 'receiver').first()

    if not friend_request:
        # Check if users are already friends or if target user exists
        target_user = None
        if int_id is not None:
            target_user = User.objects.filter(id=int_id).first()
        if not target_user:
            target_user = User.objects.filter(enrollment_number__iexact=str(request_id)).first()

        if target_user:
            already_friends = Friendship.objects.filter(
                Q(user1=request.user, user2=target_user) |
                Q(user1=target_user, user2=request.user)
            ).exists()
            if already_friends:
                name_or_enrollment = target_user.get_full_name() or target_user.enrollment_number
                messages.info(request, f'You are already friends with {name_or_enrollment}.')
                return _redirect_after_friend_action(request, target_user)

        messages.info(request, 'This friend request has already been processed or is no longer pending.')
        return _redirect_after_friend_action(request, target_user)

    # Determine other student
    other_user = friend_request.sender if friend_request.receiver == request.user else friend_request.receiver

    from coordinate.policies import is_verified_student
    if not other_user.is_active or getattr(other_user, 'is_deleted', False) or not is_verified_student(other_user):
        friend_request.delete()
        messages.error(request, 'This student account is no longer active.')
        return _redirect_after_friend_action(request, other_user)

    other_name = other_user.get_full_name() or other_user.enrollment_number
    try:
        with transaction.atomic():
            Friendship.objects.create(
                user1=request.user,
                user2=other_user,
            )
            FriendRequest.objects.filter(
                Q(sender=request.user, receiver=other_user) |
                Q(sender=other_user, receiver=request.user)
            ).delete()
        messages.success(request, f'You are now friends with {other_name}.')
        sender_name = request.user.get_full_name() or request.user.enrollment_number
        send_user_notification(
            user_id=other_user.id,
            title='Friend Request Accepted',
            content=f'{sender_name} accepted your friend request! You can now send direct messages.',
            url=f'/messages/{request.user.enrollment_number}/',
            category='friend_accepted',
            sender_user=request.user,
            badge='Friend Request Accepted',
            badge_class='bg-success-subtle text-success border border-success-subtle',
            icon='bi-person-check-fill',
            tag=f'fr-acc-{request.user.id}-{other_user.id}',
            notif_id=f'fr_acc_{request.user.id}_{other_user.id}',
        )
    except IntegrityError:
        FriendRequest.objects.filter(
            Q(sender=request.user, receiver=other_user) |
            Q(sender=other_user, receiver=request.user)
        ).delete()
        messages.info(request, f'You are already friends with {other_name}.')

    return _redirect_after_friend_action(request, other_user)


@require_POST
@login_required
@verified_student_required
def decline_friend_request(request, request_id):
    """Decline an incoming friend request by request ID, sender user ID, or enrollment number.
    Gracefully handles already-processed requests without throwing 404.
    """
    int_id = None
    try:
        int_id = int(request_id)
    except (ValueError, TypeError):
        pass

    friend_request = None
    if int_id is not None:
        friend_request = FriendRequest.objects.filter(id=int_id, receiver=request.user).select_related('sender').first()
        if not friend_request:
            friend_request = FriendRequest.objects.filter(sender_id=int_id, receiver=request.user).select_related('sender').first()

    if not friend_request:
        friend_request = FriendRequest.objects.filter(
            sender__enrollment_number__iexact=str(request_id),
            receiver=request.user,
        ).select_related('sender').first()

    if not friend_request:
        messages.info(request, 'This friend request has already been processed or is no longer pending.')
        return _redirect_after_friend_action(request)

    sender = friend_request.sender
    sender_name = sender.get_full_name() or sender.enrollment_number
    friend_request.delete()
    messages.info(request, f'Friend request from {sender_name} was declined.')
    return _redirect_after_friend_action(request, sender)



@login_required
@require_POST
def acknowledge_announcement(request, announcement_id):
    """Mark a priority announcement as received/acknowledged on first login."""
    from accounts.demo import is_guest_demo
    if is_guest_demo(request):
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest' or 'application/json' in request.headers.get('Accept', ''):
            return JsonResponse({'status': 'acknowledged', 'announcement_id': announcement_id})
        return redirect('dashboard')

    announcement = get_object_or_404(Announcement, id=announcement_id, is_active=True)
    receipt, created = AnnouncementReceipt.objects.get_or_create(
        announcement=announcement,
        user=request.user,
        defaults={'dismissed': True}
    )
    if not receipt.dismissed:
        receipt.dismissed = True
        receipt.save(update_fields=['dismissed'])

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest' or 'application/json' in request.headers.get('Accept', ''):
        return JsonResponse({
            'status': 'acknowledged',
            'acknowledged': True,
            'announcement_id': announcement.id,
            'message': 'Announcement acknowledged.',
        })

    from django.utils.http import url_has_allowed_host_and_scheme
    raw_next = request.POST.get('next') or request.META.get('HTTP_REFERER') or ''
    if raw_next and url_has_allowed_host_and_scheme(raw_next, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(raw_next)
    return redirect('dashboard')


@login_required
def announcement_list_view(request):
    """View all active announcements targeted to the current student or user."""
    from accounts.demo import is_guest_demo
    if is_guest_demo(request):
        active_announcements = list(Announcement.objects.filter(is_active=True, target_type='ALL').order_by('-created_at'))
        seen_announcement_ids = set()
    else:
        active_announcements = Announcement.get_active_for_user(request.user)
        seen_announcement_ids = set(
            AnnouncementReceipt.objects.filter(user=request.user, dismissed=True).values_list('announcement_id', flat=True)
        )

    return render(request, 'accounts/announcements_list.html', {
        'announcements': active_announcements,
        'seen_announcement_ids': seen_announcement_ids,
        'total_count': len(active_announcements),
    })


@login_required
def announcement_detail_view(request, announcement_id):
    """Full detail view of an individual campus announcement."""
    from accounts.demo import is_guest_demo
    announcement = get_object_or_404(Announcement, id=announcement_id, is_active=True)

    if not is_guest_demo(request) and not announcement.is_user_targeted(request.user):
        messages.error(request, "This announcement is not available for your account profile.")
        return redirect('dashboard')

    is_acknowledged = False
    if not is_guest_demo(request):
        is_acknowledged = AnnouncementReceipt.objects.filter(
            announcement=announcement,
            user=request.user,
            dismissed=True
        ).exists()

    return render(request, 'accounts/announcement_detail.html', {
        'announcement': announcement,
        'is_acknowledged': is_acknowledged,
    })


@require_POST
def forget_app_remembered_user(request):
    """Clear 2-week remembered user on downloaded app when user chooses to switch accounts."""
    response = JsonResponse({'success': True})
    response.delete_cookie('nexus_app_remembered_user', path='/')
    return response

def vapid_public_key_view(request):
    """Return the VAPID applicationServerKey for Browser PushManager subscriptions."""
    from django.conf import settings
    key = getattr(settings, 'VAPID_PUBLIC_KEY', '')
    return JsonResponse({'publicKey': key, 'status': 'success'})


def _is_valid_push_endpoint(endpoint: str) -> bool:
    """Ensure Web Push endpoint is a safe public HTTPS URL (prevent SSRF & oversized endpoints)."""
    if not endpoint or len(endpoint) > 1024:
        return False
    from urllib.parse import urlparse
    import ipaddress
    parsed = urlparse(endpoint)
    if parsed.scheme.lower() != 'https' or not parsed.hostname:
        return False
    host = parsed.hostname.lower().strip()
    if host in ('localhost', '127.0.0.1', '::1', '0.0.0.0') or host.endswith('.local') or host.endswith('.internal'):
        return False
    try:
        ip_obj = ipaddress.ip_address(host)
        if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_reserved or ip_obj.is_multicast:
            return False
    except ValueError:
        pass
    return True


@login_required
@require_POST
def webpush_subscribe_view(request):
    """Store or update a browser Web Push subscription for background notifications."""
    from accounts.demo import is_guest_demo
    if is_guest_demo(request):
        return JsonResponse({'status': 'error', 'message': 'Disabled in Guest Demo Mode.'}, status=403)
    import json
    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'status': 'error', 'message': 'Invalid JSON body.'}, status=400)

    endpoint = (data.get('endpoint') or '').strip()
    keys = data.get('keys') or {}
    if not isinstance(keys, dict):
        return JsonResponse({'status': 'error', 'message': 'Invalid keys payload.'}, status=400)
    p256dh = (keys.get('p256dh') or '').strip()
    auth = (keys.get('auth') or '').strip()

    if not endpoint or not p256dh or not auth:
        return JsonResponse({'status': 'error', 'message': 'Missing required subscription fields.'}, status=400)
    if not _is_valid_push_endpoint(endpoint) or len(p256dh) > 255 or len(auth) > 255:
        return JsonResponse({'status': 'error', 'message': 'Invalid or unsafe push subscription parameters.'}, status=400)

    user_agent = request.META.get('HTTP_USER_AGENT', '')[:250]
    existing = WebPushSubscription.objects.filter(endpoint=endpoint).first()
    if existing and existing.user_id != request.user.id:
        return JsonResponse({'status': 'error', 'message': 'Subscription endpoint conflict.'}, status=403)

    WebPushSubscription.objects.update_or_create(
        endpoint=endpoint,
        user=request.user,
        defaults={
            'p256dh': p256dh,
            'auth': auth,
            'user_agent': user_agent,
        }
    )
    return JsonResponse({'status': 'success', 'message': 'Push subscription active.'})


@login_required
@require_POST
def webpush_unsubscribe_view(request):
    """Remove a browser Web Push subscription."""
    from accounts.demo import is_guest_demo
    if is_guest_demo(request):
        return JsonResponse({'status': 'error', 'message': 'Disabled in Guest Demo Mode.'}, status=403)
    import json
    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'status': 'error', 'message': 'Invalid JSON body.'}, status=400)

    endpoint = (data.get('endpoint') or '').strip()
    if endpoint:
        WebPushSubscription.objects.filter(user=request.user, endpoint=endpoint).delete()
    return JsonResponse({'status': 'success', 'message': 'Push subscription removed.'})


@login_required
@require_POST
def webpush_test_view(request):
    """Trigger an end-to-end server Web Push delivery test to the current user's registered devices."""
    from accounts.notifications import dispatch_web_push

    sub_count = WebPushSubscription.objects.filter(user=request.user).count()
    if sub_count == 0:
        return JsonResponse({
            'status': 'no_subscription',
            'subscription_count': 0,
            'message': 'No active Web Push subscription found for this account yet.',
        })

    dispatch_web_push(
        request.user.id,
        {
            'title': 'Campus Nexus Background Push Test',
            'body': 'Background Web Push from Campus Nexus server is working on this device.',
            'url': '/settings/notifications/',
            'tag': f'nexus-webpush-test-{int(timezone.now().timestamp() * 1000)}',
            'category': 'system',
        },
    )
    return JsonResponse({
        'status': 'success',
        'subscription_count': sub_count,
        'message': f'Background Web Push dispatched to {sub_count} registered device(s).',
    })

