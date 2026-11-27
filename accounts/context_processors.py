"""Context processors for accounts application."""

from django.conf import settings

from accounts.demo import is_guest_demo


def early_launch_context(request):
    """Expose early_launch_mode, pending application state, incoming friend requests count, admin pending applications count, unread messages count, and session idle timeout across all templates."""
    pending_app = None
    friend_requests_count = 0
    pending_apps_count = 0
    unread_messages_count = 0
    user = getattr(request, 'user', None)
    if user and user.is_authenticated:
        cache_key = f"_early_launch_ctx_{user.pk}"
        cached = getattr(request, cache_key, None)
        if cached is not None:
            pending_app, friend_requests_count, pending_apps_count, unread_messages_count = cached
        else:
            if not getattr(user, 'verified', False):
                try:
                    from accounts.models import AccountApplication
                    pending_app = AccountApplication.objects.filter(
                        enrollment_number=user.enrollment_number,
                        approved=False,
                    ).first()
                except Exception:
                    pass
            try:
                from accounts.models import FriendRequest
                friend_requests_count = FriendRequest.objects.filter(receiver=user).count()
            except Exception:
                pass

            try:
                from accounts.models import DirectMessage
                unread_messages_count = DirectMessage.objects.filter(recipient=user, is_read=False).count()
            except Exception:
                pass

            if getattr(user, 'is_staff', False) or getattr(user, 'is_superuser', False):
                try:
                    from accounts.models import AccountApplication
                    pending_apps_count = AccountApplication.objects.filter(approved=False).count()
                except Exception:
                    pass
            setattr(request, cache_key, (pending_app, friend_requests_count, pending_apps_count, unread_messages_count))

    is_app = bool(
        request.COOKIES.get('nexus_standalone_app') == '1' or
        request.headers.get('X-Nexus-App') == '1' or
        request.session.get('is_downloaded_app', False)
    )

    try:
        from accounts.models import PlatformRuntimeState
        punish_enabled = PlatformRuntimeState.objects.filter(key='light_mode_punishment_enabled').values_list('value_text', flat=True).first()
        if punish_enabled is None:
            punish_enabled = 'true'
        punish_placement = PlatformRuntimeState.objects.filter(key='light_mode_punishment_placement').values_list('value_text', flat=True).first() or 'bottom_right'
    except Exception:
        punish_enabled = 'true'
        punish_placement = 'bottom_right'

    return {
        'is_guest_demo': is_guest_demo(request),
        'early_launch_mode': getattr(settings, 'EARLY_LAUNCH_MODE', False),
        'pending_permanent_application': pending_app,
        'incoming_friend_requests_count': friend_requests_count,
        'unread_messages_count': unread_messages_count,
        'pending_applications_count': pending_apps_count,
        'session_idle_timeout': (14 * 86400) if is_app else getattr(settings, 'SESSION_IDLE_TIMEOUT', 14 * 86400),
        'is_downloaded_app': is_app,
        'app_remembered_user': request.COOKIES.get('nexus_app_remembered_user', ''),
        'light_punishment_enabled': punish_enabled,
        'light_punishment_placement': punish_placement,
    }
