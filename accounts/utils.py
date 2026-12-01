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


_ARCHIVE_EXTS = frozenset({
    'zip', 'tar', 'gz', 'bz2', 'xz', '7z', 'rar', 'tgz', 'tbz2', 'txz', 'lzma', 'zst',
})

_EXECUTABLE_SCRIPT_EXTS = frozenset({
    'php', 'phtml', 'php3', 'php4', 'php5', 'php7', 'php8', 'phar',
    'exe', 'dll', 'bat', 'cmd', 'com', 'scr', 'msi', 'hta', 'lnk', 'reg', 'inf',
    'sh', 'bash', 'zsh', 'ps1', 'psm1', 'vbs', 'vbe',
    'js', 'mjs', 'cjs', 'jsx', 'ts', 'jsp', 'jspx', 'asp', 'aspx', 'cgi', 'pl', 'py', 'pyc', 'rb',
    'html', 'htm', 'xhtml', 'svg', 'xml', 'xsl', 'xslt', 'swf',
    'apk', 'ipa', 'jar', 'war', 'iso', 'img', 'cab',
})

_SPOOFABLE_FORMAT_EXTS = frozenset({
    'png', 'jpg', 'jpeg', 'webp', 'gif', 'bmp', 'tiff', 'tif', 'ico',
    'pdf', 'txt', 'csv', 'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx',
})

_DISALLOWED_INTERMEDIATE_EXTS = _EXECUTABLE_SCRIPT_EXTS | _ARCHIVE_EXTS | _SPOOFABLE_FORMAT_EXTS


def _is_benign_version_segment(token: str) -> bool:
    """Allow date/timestamp/version dot segments like 04, 18, 2026, or v2 in filenames."""
    import re
    if token.isdigit():
        return True
    if re.fullmatch(r'v\d+(?:_\d+)*', token):
        return True
    if re.fullmatch(r'\d{2,4}[-_]\d{1,2}(?:[-_]\d{1,2})?', token):
        return True
    return False


def validate_filename_extensions(
    filename: str,
    allowed_exts: tuple,
    *,
    allow_all_final: bool = False,
):
    """
    Validate filename against missing extensions, path characters, trailing dots,
    and dangerous/spoofed multi-extensions (e.g. file.zip.txt, file.php.png).
    Returns (is_valid: bool, error_message: str, clean_ext: str).
    """
    import os
    raw = str(filename or '')
    if '\x00' in raw or any(ord(c) < 32 for c in raw):
        return False, "Filename contains invalid control characters.", ""

    basename = os.path.basename(raw.replace('\\', '/'))
    if not basename or basename != basename.rstrip('. '):
        return False, "File must have a valid filename and extension.", ""

    if '.' not in basename:
        return False, "File must have a valid extension.", ""

    parts = basename.lower().split('.')
    if len(parts) < 2 or not parts[0]:
        return False, "File must have a valid extension.", ""

    final_ext = parts[-1]
    if not allow_all_final and final_ext not in allowed_exts:
        return False, f"File extension .{final_ext} is not permitted. Allowed formats: {', '.join(allowed_exts)}.", ""

    for token in parts[1:-1]:
        if not token:
            return False, "Malformed multi-dot filename is not permitted.", ""
        if _is_benign_version_segment(token):
            continue
        if token in _DISALLOWED_INTERMEDIATE_EXTS:
            return (
                False,
                f"Multi-extension filenames containing '.{token}' before '.{final_ext}' are not permitted.",
                "",
            )

    return True, "", final_ext


def _detect_magic_signature(header: bytes, include_non_archive: bool = True) -> str:
    """Detect disguised archive, executable, PDF, or image headers from leading bytes."""
    if not header:
        return ""
    archive_sigs = (
        (b'PK\x03\x04', "ZIP archive"),
        (b'PK\x05\x06', "ZIP archive"),
        (b'PK\x07\x08', "ZIP archive"),
        (b'Rar!\x1a\x07', "RAR archive"),
        (b"7z\xbc\xaf'\x1c", "7z archive"),
        (b'\x1f\x8b\x08', "GZIP archive"),
        (b'BZh', "BZIP2 archive"),
        (b'\xfd7zXZ\x00', "XZ archive"),
    )
    for magic, label in archive_sigs:
        if header.startswith(magic):
            return label

    if not include_non_archive:
        return ""

    other_sigs = (
        (b'MZ', "executable"),
        (b'\x7fELF', "ELF binary"),
        (b'\xfe\xed\xfa\xce', "Mach-O binary"),
        (b'\xfe\xed\xfa\xcf', "Mach-O binary"),
        (b'\xcf\xfa\xed\xfe', "Mach-O binary"),
        (b'%PDF-', "PDF document"),
        (b'\x89PNG\r\n\x1a\n', "PNG image"),
        (b'\xff\xd8\xff', "JPEG image"),
        (b'GIF87a', "GIF image"),
        (b'GIF89a', "GIF image"),
    )
    for magic, label in other_sigs:
        if header.startswith(magic):
            return label
    if header.startswith(b'RIFF') and len(header) >= 12 and header[8:12] == b'WEBP':
        return "WebP image"
    return ""


def _inspect_zip_archive(file_obj, pos: int, file_size: int, max_uncompressed_bytes: int = 25 * 1024 * 1024):
    """
    Validate a ZIP archive against zipbombs, nested/disguised archives, symlinks,
    path traversal, and multi-extension entry spoofing.
    Returns (is_valid: bool, error_message: str, actual_total_bytes: int).
    """
    import zipfile
    import stat

    max_entries = 25
    max_ratio = 20.0
    chunk_size = 64 * 1024
    nested_exts = tuple(f'.{e}' for e in _ARCHIVE_EXTS)

    try:
        file_obj.seek(pos)
        with zipfile.ZipFile(file_obj, 'r') as zf:
            infos = zf.infolist()
            if len(infos) > max_entries:
                file_obj.seek(pos)
                return False, f"ZIP archive contains too many files (maximum allowed is {max_entries}).", 0

            total_declared = sum(info.file_size for info in infos)
            compressed_size = max(file_size, 1)

            if total_declared > max_uncompressed_bytes:
                file_obj.seek(pos)
                return False, "ZIP archive decompressed size exceeds the 25 MB safety limit.", 0

            if (total_declared / compressed_size) > 10.0 and total_declared > 256 * 1024:
                file_obj.seek(pos)
                return False, "ZIP archive rejected: Compression ratio exceeds safe limits (potential zipbomb).", 0

            if (total_declared / compressed_size) > max_ratio:
                file_obj.seek(pos)
                return False, "ZIP archive rejected: Compression ratio exceeds maximum allowed limit.", 0

            actual_total_bytes = 0
            for info in infos:
                if info.flag_bits & 0x1:
                    file_obj.seek(pos)
                    return False, "Encrypted ZIP archives are not permitted.", 0
                if stat.S_ISLNK((info.external_attr >> 16) & 0xFFFF):
                    file_obj.seek(pos)
                    return False, "Symbolic links inside ZIP archives are not permitted.", 0
                if '..' in info.filename or info.filename.startswith(('/', '\\')):
                    file_obj.seek(pos)
                    return False, "ZIP archive contains unsafe path references.", 0
                if info.is_dir():
                    continue

                entry_lower = info.filename.lower()
                if any(entry_lower.endswith(ne) for ne in nested_exts):
                    file_obj.seek(pos)
                    return False, "Nested archives are not permitted inside ZIP uploads.", 0

                if '.' in info.filename.rsplit('/', 1)[-1].rsplit('\\', 1)[-1]:
                    entry_valid, entry_err, entry_ext = validate_filename_extensions(
                        info.filename, (), allow_all_final=True
                    )
                    if not entry_valid:
                        file_obj.seek(pos)
                        return False, f"Unsafe entry filename inside ZIP archive: {entry_err}", 0
                    if entry_ext in _EXECUTABLE_SCRIPT_EXTS or entry_ext in _ARCHIVE_EXTS:
                        file_obj.seek(pos)
                        return False, f"Disallowed file type '.{entry_ext}' inside ZIP archive.", 0

                if info.compress_size <= 0 and info.file_size > 0:
                    file_obj.seek(pos)
                    return False, "Malformed ZIP entry metadata.", 0
                if info.compress_size > 0 and (info.file_size / info.compress_size) > max_ratio and info.file_size > 64 * 1024:
                    file_obj.seek(pos)
                    return False, "ZIP entry compression ratio exceeds safe limits.", 0

                entry_bytes = 0
                with zf.open(info, 'r') as entry_stream:
                    while True:
                        chunk = entry_stream.read(chunk_size)
                        if not chunk:
                            break
                        if entry_bytes == 0:
                            disguised = _detect_magic_signature(chunk[:32], include_non_archive=False)
                            if disguised:
                                file_obj.seek(pos)
                                return False, f"Nested or disguised {disguised} is not permitted inside ZIP uploads.", 0
                        entry_bytes += len(chunk)
                        actual_total_bytes += len(chunk)
                        if actual_total_bytes > max_uncompressed_bytes or entry_bytes > max_uncompressed_bytes:
                            file_obj.seek(pos)
                            return False, "ZIP archive actual decompressed stream exceeds the 25 MB safety limit.", 0
                        if (actual_total_bytes / compressed_size) > max_ratio and actual_total_bytes > 256 * 1024:
                            file_obj.seek(pos)
                            return False, "ZIP archive stream ratio indicates a potential zipbomb.", 0

        file_obj.seek(pos)
        return True, "", actual_total_bytes
    except zipfile.BadZipFile:
        file_obj.seek(pos)
        return False, "Corrupted or invalid ZIP archive.", 0
    except Exception as e:
        file_obj.seek(pos)
        return False, f"ZIP archive validation failed: {str(e)}", 0


def validate_uploaded_media(
    file_obj,
    max_size_mb: int = 10,
    allowed_exts: tuple = None,
    max_zip_uncompressed_bytes: int = 25 * 1024 * 1024,
):
    """
    Validates uploaded media and documents against size, multi-extension spoofing,
    MIME/magic-byte mismatches, Pillow pixel-flood decompression bombs, and Zipbombs.
    Returns (is_valid: bool, error_message: str).
    """
    if not file_obj:
        return True, ""

    if allowed_exts is None:
        allowed_exts = ('png', 'jpg', 'jpeg', 'webp', 'pdf', 'txt', 'zip')

    # 1. File size check
    max_bytes = max_size_mb * 1024 * 1024
    file_size = getattr(file_obj, 'size', None)
    pos = file_obj.tell() if hasattr(file_obj, 'tell') else 0
    if file_size is None:
        file_obj.seek(0, 2)
        file_size = file_obj.tell()
        file_obj.seek(pos)
    if file_size > max_bytes:
        return False, f"File exceeds the maximum allowed size of {max_size_mb} MB."

    # 2. Multi-extension & allowed-extension check
    name = getattr(file_obj, 'name', '')
    ext_valid, ext_err, ext = validate_filename_extensions(name, allowed_exts)
    if not ext_valid:
        return False, ext_err

    # 3. Read initial header bytes
    header = file_obj.read(1024)
    file_obj.seek(pos)

    # 4. Image inspection & Decompression bomb protection
    if ext in ('png', 'jpg', 'jpeg', 'webp'):
        header_lower = header.lower()
        if b'<?php' in header_lower or b'<script' in header_lower or b'<svg' in header_lower:
            return False, "Uploaded file is not a valid image (embedded script signature detected)."
        expected_formats = {'png': 'png', 'jpg': 'jpeg', 'jpeg': 'jpeg', 'webp': 'webp'}
        try:
            from PIL import Image
            Image.MAX_IMAGE_PIXELS = 16_000_000
            file_obj.seek(pos)
            with Image.open(file_obj) as img:
                img.verify()
                img_format = (img.format or '').lower()
                if img_format != expected_formats[ext]:
                    file_obj.seek(pos)
                    return False, f"Uploaded file is not a valid image (content format '{img_format or 'unknown'}' does not match '.{ext}')."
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
            return False, f"Uploaded file is not a valid image: {err_str}"

    # 5. PDF magic number inspection
    elif ext == 'pdf':
        if not header.startswith(b'%PDF-'):
            return False, "Invalid PDF file: Missing standard PDF header."

    # 6. Plain-text inspection (reject disguised archives, binaries, and polyglots)
    elif ext == 'txt':
        disguised = _detect_magic_signature(header, include_non_archive=True)
        if disguised:
            return False, f"Invalid text file: content appears to be a disguised {disguised}."
        file_obj.seek(pos)
        content = file_obj.read(max_bytes + 1)
        file_obj.seek(pos)
        if b'\x00' in content:
            return False, "Invalid text file: binary content is not permitted."
        try:
            content.decode('utf-8')
        except UnicodeDecodeError:
            return False, "Invalid text file: file must be valid UTF-8 text."

    # 7. ZIP archive inspection & Zipbomb defense (header + bounded streaming decompression)
    elif ext == 'zip':
        zip_valid, zip_err, _ = _inspect_zip_archive(
            file_obj, pos, file_size, max_uncompressed_bytes=max_zip_uncompressed_bytes
        )
        if not zip_valid:
            return False, zip_err

    file_obj.seek(pos)
    return True, ""


def validate_uploaded_media_batch(
    files,
    *,
    max_files: int = 5,
    max_size_mb: int = 10,
    max_total_mb: int = 25,
    max_total_zip_uncompressed_mb: int = 25,
    allowed_exts: tuple = None,
):
    """
    Validate a list of uploaded files enforcing per-file limits, file count cap,
    aggregate request payload size cap, and aggregate ZIP decompression budget.
    Returns (is_valid: bool, error_message: str).
    """
    file_list = [f for f in (files or []) if f]
    if not file_list:
        return True, ""

    if len(file_list) > max_files:
        return False, f"You can attach at most {max_files} files per report."

    total_bytes = sum(getattr(f, 'size', 0) or 0 for f in file_list)
    if total_bytes > max_total_mb * 1024 * 1024:
        return False, f"Total attachment size exceeds the {max_total_mb} MB combined limit."

    remaining_zip_budget = max_total_zip_uncompressed_mb * 1024 * 1024
    for f in file_list:
        is_valid, err_msg = validate_uploaded_media(
            f,
            max_size_mb=max_size_mb,
            allowed_exts=allowed_exts,
            max_zip_uncompressed_bytes=max(remaining_zip_budget, 1),
        )
        if not is_valid:
            return False, err_msg
        if getattr(f, 'name', '').lower().endswith('.zip'):
            pos = f.tell() if hasattr(f, 'tell') else 0
            _, _, actual_zip_bytes = _inspect_zip_archive(
                f, pos, getattr(f, 'size', 0) or 0, max_uncompressed_bytes=max(remaining_zip_budget, 1)
            )
            remaining_zip_budget -= actual_zip_bytes
            if remaining_zip_budget < 0:
                return False, f"Combined ZIP archive contents exceed the {max_total_zip_uncompressed_mb} MB safety limit."

    return True, ""


def sanitize_upload_filename(original_name: str, fallback_ext: str = 'bin') -> str:
    """Return a UUID-randomized filename preserving only the validated single extension."""
    import uuid
    import os
    basename = os.path.basename(str(original_name or '').replace('\\', '/'))
    ext = basename.rsplit('.', 1)[-1].lower() if '.' in basename else fallback_ext
    ext = ''.join(ch for ch in ext if ch.isalnum()) or fallback_ext
    return f"{uuid.uuid4().hex}.{ext}"


def sanitize_uploaded_profile_photo(photo, max_size_mb: int = 5):
    """
    Validate and re-encode an uploaded profile photo to a sanitized 1024x1024 JPEG.
    Returns (InMemoryUploadedFile | None, error_message: str).
    """
    import uuid
    from io import BytesIO
    from PIL import Image
    from django.core.files.uploadedfile import InMemoryUploadedFile

    is_valid, err_msg = validate_uploaded_media(
        photo, max_size_mb=max_size_mb, allowed_exts=('jpg', 'jpeg', 'png', 'webp')
    )
    if not is_valid:
        return None, err_msg

    try:
        photo.seek(0)
        with Image.open(photo) as img:
            buffer = BytesIO()
            rgb_img = img.convert('RGB')
            rgb_img.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
            rgb_img.save(buffer, format='JPEG', quality=85, optimize=True)
            buffer.seek(0)
            clean_photo = InMemoryUploadedFile(
                file=buffer,
                field_name='profile_photo',
                name=f"{uuid.uuid4().hex}.jpg",
                content_type='image/jpeg',
                size=buffer.getbuffer().nbytes,
                charset=None,
            )
        return clean_photo, ""
    except Exception:
        return None, "Uploaded file is not a valid image."

