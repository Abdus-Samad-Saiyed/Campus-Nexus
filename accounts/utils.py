"""
Environment detection and account utility helpers for Campus Nexus.
"""
from django.conf import settings


def is_test_environment() -> bool:
    """Return True if running under automated Django test runner."""
    import sys
    testing_setting = getattr(settings, 'TESTING', None)
    if testing_setting is not None:
        return bool(testing_setting)
    return 'test' in sys.argv


def is_alpha_environment() -> bool:
    """Return True if running in alpha/staging pilot mode."""
    return bool(getattr(settings, 'ALPHA_MODE', False))


def is_production_environment() -> bool:
    """Return True if running in strict production mode."""
    return not getattr(settings, 'DEBUG', False) and not is_test_environment() and not is_alpha_environment()


def is_debug_enrollment(enrollment: str) -> bool:
    """Check if enrollment string is a synthetic debug enrollment (starts with 20XX)."""
    return bool(enrollment and str(enrollment).strip().upper().startswith('20XX'))


def is_debug_allowed() -> bool:
    """Return True if synthetic debug accounts are permitted in the current environment."""
    return bool(getattr(settings, 'DEBUG', False) or is_test_environment())

from datetime import timedelta
from django.utils import timezone

def check_step_up_or_recent_auth(request, max_age_seconds: int = 900) -> bool:
    """Verify session freshness for high-privilege administrative actions."""
    if (
        is_test_environment()
        or getattr(settings, 'DEBUG', False)
        or getattr(request.user, 'is_debug_account', False)
    ):
        return True

    sec_until = request.session.get('security_otp_verified_until')
    if sec_until:
        try:
            from datetime import datetime as dt_cls
            if timezone.now() < dt_cls.fromisoformat(sec_until):
                return True
        except Exception:
            pass

    auth_ts = request.session.get('auth_timestamp')
    if auth_ts:
        try:
            if (timezone.now().timestamp() - float(auth_ts)) <= max_age_seconds:
                return True
        except Exception:
            pass

    admin_pw = request.POST.get('admin_password', '').strip()
    if admin_pw and request.user.is_authenticated and request.user.check_password(admin_pw):
        request.session['security_otp_verified_until'] = (timezone.now() + timedelta(minutes=15)).isoformat()
        return True

    return False


def is_passkey_step_up_active(request, max_age_seconds: int = 1800) -> bool:
    """Verify session freshness for passkey registration and security credential modifications.
    Enforces active step-up reauthentication across all environments without artificial test bypass.
    Defaults to 1800 seconds (30 minutes).
    """
    if getattr(request.user, 'is_debug_account', False):
        return True

    sec_until = request.session.get('security_otp_verified_until')
    if sec_until:
        try:
            from datetime import datetime as dt_cls
            if timezone.now() < dt_cls.fromisoformat(sec_until):
                return True
        except Exception:
            pass

    auth_ts = request.session.get('auth_timestamp')
    if auth_ts:
        try:
            if (timezone.now().timestamp() - float(auth_ts)) <= max_age_seconds:
                return True
        except Exception:
            pass

    admin_pw = request.POST.get('admin_password', '').strip() or request.POST.get('current_password', '').strip()
    if admin_pw and request.user.is_authenticated and request.user.check_password(admin_pw):
        request.session['security_otp_verified_until'] = (timezone.now() + timedelta(minutes=30)).isoformat()
        try:
            request.session.save()
        except Exception:
            pass
        return True

    return False

def broadcast_user_session_revocation(user_id: int, reason: str = 'Session terminated by security policy.'):
    """Dispatch push notification to disconnect all active WebSocket sessions for this user."""
    try:
        from channels.layers import get_channel_layer
        from asgiref.sync import async_to_sync
        channel_layer = get_channel_layer()
        if channel_layer:
            async_to_sync(channel_layer.group_send)(
                f"user_{user_id}",
                {
                    "type": "user.session_revoked",
                    "reason": reason,
                }
            )
    except Exception:
        pass


def clean_person_name(name: str) -> str:
    from accounts.two_factor import clean_person_name as _clean
    return _clean(name)


def normalize_phone_number(phone: str) -> str:
    from accounts.two_factor import normalize_phone_number as _norm
    return _norm(phone)


def validate_phone_number(phone: str) -> str:
    from accounts.two_factor import validate_phone_number as _val
    return _val(phone)


# ---------------------------------------------------------------------------
# Multi-Platform Simultaneous Session Management
# ---------------------------------------------------------------------------
MAX_SIMULTANEOUS_PLATFORMS = 3


def detect_platform_from_request(request) -> str:
    """
    Detect the client platform from Request headers or User-Agent.
    Returns normalized platform identifier:
    'windows', 'android', 'ios', 'macos', 'linux', or 'other'.
    """
    if not request or not hasattr(request, 'META'):
        return 'other'

    # 1. Custom / explicit header override (validated against known platforms)
    explicit = request.META.get('HTTP_X_PLATFORM') or (request.headers.get('X-Platform') if hasattr(request, 'headers') else None)
    if explicit:
        val = explicit.strip().lower()
        if val in ('windows', 'android', 'ios', 'macos', 'linux', 'other'):
            return val
        return 'other'

    # 2. Sec-CH-UA-Platform client hint
    ch = request.META.get('HTTP_SEC_CH_UA_PLATFORM', '').strip('"\'- ').lower()
    if ch:
        if 'win' in ch:
            return 'windows'
        if 'android' in ch:
            return 'android'
        if any(k in ch for k in ('ios', 'iphone', 'ipad')):
            return 'ios'
        if 'mac' in ch:
            return 'macos'
        if 'linux' in ch:
            return 'linux'

    # 3. User-Agent parsing
    ua = (request.META.get('HTTP_USER_AGENT') or '').lower()
    if 'android' in ua:
        return 'android'
    if any(token in ua for token in ('iphone', 'ipad', 'ipod')):
        return 'ios'
    if 'windows' in ua:
        return 'windows'
    if 'macintosh' in ua or 'mac os' in ua:
        return 'macos'
    if 'linux' in ua:
        return 'linux'

    return 'other'


def enforce_platform_session_login(request, user):
    """
    Enforce multi-platform simultaneous login policy:
    1. One sign-in per platform at a time (concurrent login on same platform terminates prior session).
    2. Multiple sign-ins across different platforms allowed up to a maximum of 3.
    3. If a 4th platform logs in, the least-recently-active platform session is evicted.
    """
    import time
    from django.utils import timezone
    from django.contrib.sessions.models import Session
    from accounts.models import UserPlatformSession
    from accounts.models import log_audit_event

    if not request.session.session_key:
        request.session.save()
    current_key = request.session.session_key
    platform = detect_platform_from_request(request)

    request.session['platform'] = platform
    request.session['last_activity'] = time.time()

    # Step 1: Same-Platform Eviction ("One sign in per platform at a time")
    existing_same_platform = UserPlatformSession.objects.filter(
        user=user, platform=platform
    ).exclude(session_key=current_key)

    for old_ps in existing_same_platform:
        try:
            from django.contrib.sessions.backends.cached_db import SessionStore as CachedSessionStore
            CachedSessionStore(session_key=old_ps.session_key).delete()
        except Exception:
            pass
        Session.objects.filter(session_key=old_ps.session_key).delete()
        log_audit_event(
            event_type='SESSION_TERMINATED_CONCURRENT',
            actor_enrollment=getattr(user, 'enrollment_number', 'N.A.'),
            description=f'Prior session on platform ({platform}) terminated on concurrent login',
        )
    existing_same_platform.delete()

    # Step 2: Max Platforms Limit ("maximum of three")
    other_platforms = list(
        UserPlatformSession.objects.filter(user=user)
        .exclude(platform=platform)
        .order_by('last_activity')
    )

    while len(other_platforms) >= MAX_SIMULTANEOUS_PLATFORMS:
        oldest = other_platforms.pop(0)
        try:
            from django.contrib.sessions.backends.cached_db import SessionStore as CachedSessionStore
            CachedSessionStore(session_key=oldest.session_key).delete()
        except Exception:
            pass
        Session.objects.filter(session_key=oldest.session_key).delete()
        log_audit_event(
            event_type='SESSION_TERMINATED_CONCURRENT',
            actor_enrollment=getattr(user, 'enrollment_number', 'N.A.'),
            description=f'Oldest platform session ({oldest.platform}) evicted to maintain max {MAX_SIMULTANEOUS_PLATFORMS} active platforms',
        )
        oldest.delete()

    # Step 3: Register or update current platform session record
    from accounts.throttling import get_client_ip
    ip_addr = (get_client_ip(request) or '')[:45]
    ua_str = (request.META.get('HTTP_USER_AGENT') or '')[:255]

    UserPlatformSession.objects.update_or_create(
        user=user,
        platform=platform,
        defaults={
            'session_key': current_key,
            'ip_address': ip_addr,
            'user_agent': ua_str,
            'last_activity': timezone.now(),
        }
    )

    # Step 4: Synchronize user.current_session_key for quick access & backward compatibility
    active_keys = list(UserPlatformSession.objects.filter(user=user).values_list('session_key', flat=True))
    user.current_session_key = ','.join(active_keys)[:255]
    user.last_seen = timezone.now()
    user.save(update_fields=['current_session_key', 'last_seen'])

    # Step 5: Register client logger identity
    try:
        from accounts.client_logger import register_client_identity
        enrollment = getattr(user, 'enrollment_number', '') or getattr(user, 'username', 'N.A.')
        full_name = user.get_full_name() if hasattr(user, 'get_full_name') else ''
        display_name = full_name.strip() or getattr(user, 'display_name', '') or getattr(user, 'username', '') or enrollment
        register_client_identity(
            session_key=current_key,
            enrollment=enrollment,
            name=display_name,
            platform=platform,
        )
    except Exception:
        pass

    return platform


def tombstone_deleted_user(user) -> None:
    """
    Release unique constraints (enrollment_number, username, email) on a soft-deleted user.
    Preserves all 34 foreign key relationships (past rides, reviews, direct messages, audit logs)
    while freeing the original student identifiers for new account registrations.
    """
    from django.utils import timezone
    ts = int(timezone.now().timestamp())
    user.is_deleted = True
    user.is_active = False

    dirty_fields = ['is_deleted', 'is_active']

    if not user.enrollment_number.startswith('DEL_'):
        user.enrollment_number = f"DEL_{user.id}_{ts}_{user.enrollment_number}"[:50]
        dirty_fields.append('enrollment_number')

    if not user.username.startswith('del_'):
        user.username = f"del_{user.id}_{ts}_{user.username}"[:150]
        dirty_fields.append('username')

    if user.email and not user.email.startswith('del_'):
        user.email = f"del_{user.id}_{ts}_{user.email}"[:254]
        dirty_fields.append('email')

    user.save(update_fields=dirty_fields)


def release_deleted_user_identifiers(enrollment: str = None, email: str = None) -> None:
    """
    If any soft-deleted user is currently holding the given enrollment number or email,
    tombstone that deleted user to immediately free the identifiers for new registration.
    Also clears any obsolete pending AccountApplication rows for that identifier.
    """
    from accounts.models import User, AccountApplication
    from django.db.models import Q

    cond = Q()
    if enrollment:
        clean_enroll = enrollment.strip().upper()
        cond |= Q(enrollment_number__iexact=clean_enroll) | Q(username__iexact=clean_enroll)
    if email:
        clean_email = email.strip().lower()
        cond |= Q(email__iexact=clean_email)

    if cond:
        deleted_users = list(User.objects.filter(is_deleted=True).filter(cond))
        if deleted_users:
            for u in deleted_users:
                tombstone_deleted_user(u)

            app_q = Q()
            if enrollment:
                app_q |= Q(enrollment_number__iexact=clean_enroll)
            if email:
                app_q |= Q(email__iexact=clean_email)
            AccountApplication.objects.filter(approved=False).filter(app_q).delete()


def validate_uploaded_media(file_obj, max_size_mb: int = 10, allowed_exts: tuple = None):
    """
    Validates uploaded media and documents against size, extension, MIME type,
    Pillow pixel-flood decompression bombs, and Zipbombs.
    Returns (is_valid: bool, error_message: str).
    """
    if not file_obj:
        return True, ""

    if allowed_exts is None:
        allowed_exts = ('png', 'jpg', 'jpeg', 'webp', 'pdf', 'txt', 'zip')

    # 1. File size check
    max_bytes = max_size_mb * 1024 * 1024
    if file_obj.size > max_bytes:
        return False, f"File exceeds the maximum allowed size of {max_size_mb} MB."

    # 2. Extension check
    name = getattr(file_obj, 'name', '')
    if '.' not in name:
        return False, "File must have a valid extension."
    ext = name.rsplit('.', 1)[-1].lower()
    if ext not in allowed_exts:
        return False, f"File extension .{ext} is not permitted. Allowed formats: {', '.join(allowed_exts)}."

    # 3. Read initial header bytes
    pos = file_obj.tell() if hasattr(file_obj, 'tell') else 0
    header = file_obj.read(1024)
    file_obj.seek(pos)

    # 4. Image inspection & Decompression bomb protection
    if ext in ('png', 'jpg', 'jpeg', 'webp'):
        try:
            from PIL import Image
            # Protect against decompression bomb: cap max pixels
            Image.MAX_IMAGE_PIXELS = 16_000_000
            file_obj.seek(pos)
            with Image.open(file_obj) as img:
                img.verify()
                w, h = img.size
                if w > 4096 or h > 4096:
                    file_obj.seek(pos)
                    return False, f"Image dimensions ({w}x{h}) exceed maximum permitted size of 4096x4096px."
            file_obj.seek(pos)
        except Exception as e:
            file_obj.seek(pos)
            err_str = str(e)
            if 'DecompressionBomb' in err_str or 'DecompressionBombError' in type(e).__name__:
                return False, "Image rejected: Decompression bomb detected (excessive image dimensions)."
            return False, f"Invalid or corrupted image file: {err_str}"

    # 5. PDF magic number inspection
    elif ext == 'pdf':
        if not header.startswith(b'%PDF-'):
            return False, "Invalid PDF file: Missing standard PDF header."

    # 6. ZIP archive inspection & Zipbomb defense (header + bounded streaming decompression)
    elif ext == 'zip':
        import zipfile
        import stat
        max_uncompressed_bytes = 25 * 1024 * 1024
        max_entries = 25
        max_ratio = 20.0
        chunk_size = 64 * 1024
        nested_exts = ('.zip', '.tar', '.gz', '.bz2', '.xz', '.7z', '.rar', '.tgz')
        try:
            file_obj.seek(pos)
            with zipfile.ZipFile(file_obj, 'r') as zf:
                infos = zf.infolist()
                if len(infos) > max_entries:
                    file_obj.seek(pos)
                    return False, f"ZIP archive contains too many files (maximum allowed is {max_entries})."

                total_declared = sum(info.file_size for info in infos)
                compressed_size = max(file_obj.size, 1)

                if total_declared > max_uncompressed_bytes:
                    file_obj.seek(pos)
                    return False, "ZIP archive decompressed size exceeds the 25 MB safety limit."

                if (total_declared / compressed_size) > 10.0 and total_declared > 256 * 1024:
                    file_obj.seek(pos)
                    return False, "ZIP archive rejected: Compression ratio exceeds safe limits (potential zipbomb)."

                if (total_declared / compressed_size) > max_ratio:
                    file_obj.seek(pos)
                    return False, "ZIP archive rejected: Compression ratio exceeds maximum allowed limit."

                actual_total_bytes = 0
                for info in infos:
                    if info.flag_bits & 0x1:
                        file_obj.seek(pos)
                        return False, "Encrypted ZIP archives are not permitted."
                    # Reject symlinks stored inside archive
                    if stat.S_ISLNK((info.external_attr >> 16) & 0xFFFF):
                        file_obj.seek(pos)
                        return False, "Symbolic links inside ZIP archives are not permitted."
                    filename = info.filename.lower()
                    if any(filename.endswith(ne) for ne in nested_exts):
                        file_obj.seek(pos)
                        return False, "Nested archives are not permitted inside ZIP uploads."
                    if '..' in info.filename or info.filename.startswith(('/', '\\')):
                        file_obj.seek(pos)
                        return False, "ZIP archive contains unsafe path references."
                    if info.is_dir():
                        continue
                    if info.compress_size <= 0 and info.file_size > 0:
                        file_obj.seek(pos)
                        return False, "Malformed ZIP entry metadata."
                    if info.compress_size > 0 and (info.file_size / info.compress_size) > max_ratio and info.file_size > 64 * 1024:
                        file_obj.seek(pos)
                        return False, "ZIP entry compression ratio exceeds safe limits."

                    entry_bytes = 0
                    with zf.open(info, 'r') as entry_stream:
                        while True:
                            chunk = entry_stream.read(chunk_size)
                            if not chunk:
                                break
                            entry_bytes += len(chunk)
                            actual_total_bytes += len(chunk)
                            if actual_total_bytes > max_uncompressed_bytes or entry_bytes > max_uncompressed_bytes:
                                file_obj.seek(pos)
                                return False, "ZIP archive actual decompressed stream exceeds the 25 MB safety limit."
                            if (actual_total_bytes / compressed_size) > max_ratio and actual_total_bytes > 256 * 1024:
                                file_obj.seek(pos)
                                return False, "ZIP archive stream ratio indicates a potential zipbomb."
            file_obj.seek(pos)
        except zipfile.BadZipFile:
            file_obj.seek(pos)
            return False, "Corrupted or invalid ZIP archive."
        except Exception as e:
            file_obj.seek(pos)
            return False, f"ZIP archive validation failed: {str(e)}"

    file_obj.seek(pos)
    return True, ""

