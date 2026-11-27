from .group_service import (
    create_group,
    update_group_details,
    update_member_limit,
    set_admission_mode,
    toggle_recruitment,
)
from .application_service import (
    submit_application,
    withdraw_application,
    reject_application,
)
from .admission_service import (
    approve_manual,
)
from .objection_service import (
    record_objection,
    withdraw_objection,
)
from .membership_service import (
    update_planned_stay,
    leave_group,
    remove_member,
)
from .ownership_service import (
    transfer_ownership,
    claim_ownership,
)
from .reputation_service import (
    issue_review_invitations,
    submit_review,
    submit_complaint,
    rebuild_reputation_snapshot,
)

__all__ = [
    'create_group',
    'update_group_details',
    'update_member_limit',
    'set_admission_mode',
    'toggle_recruitment',
    'submit_application',
    'withdraw_application',
    'reject_application',
    'approve_manual',
    'record_objection',
    'withdraw_objection',
    'update_planned_stay',
    'leave_group',
    'remove_member',
    'transfer_ownership',
    'claim_ownership',
    'issue_review_invitations',
    'submit_review',
    'submit_complaint',
    'rebuild_reputation_snapshot',
    'notify_accommodate_user',
]


def notify_accommodate_user(
    recipient_user,
    title: str,
    content: str,
    url: str,
    sender_user=None,
    tag: str = '',
) -> None:
    """Dispatch real-time WebSocket and background WebPush notifications for Accommodate stay workflows."""
    if not recipient_user or (sender_user and getattr(recipient_user, 'pk', None) == getattr(sender_user, 'pk', None)):
        return
    try:
        from accounts.notifications import send_user_notification
        send_user_notification(
            recipient_user.pk,
            title=title,
            content=content,
            url=url,
            category='accommodate',
            sender_user=sender_user,
            badge='Accommodate',
            badge_class='bg-info-subtle text-info border border-info-subtle',
            icon='bi-buildings-fill',
            tag=tag,
        )
    except Exception:
        pass
