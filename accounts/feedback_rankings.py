"""Rank public community and contributor bug reports separately."""

from django.db.models import Count, Q

from accounts.models import Contributor, PlatformFeedback


def public_bug_reports():
    return PlatformFeedback.objects.filter(is_private=False, feedback_type='BUG')


def contributor_credit():
    active_contributors = Contributor.objects.filter(is_active=True, user__isnull=False).values('user_id')
    return (
        Q(user__is_staff=True) | Q(user__is_superuser=True) | Q(user_id__in=active_contributors)
        | (Q(user__isnull=True) & (
            Q(reported_by__is_staff=True) | Q(reported_by__is_superuser=True)
            | Q(reported_by_id__in=active_contributors)
        ))
    )


def bug_leaderboard(*, contributors=False, limit=5):
    reports = public_bug_reports().exclude(submitter_name='')
    credit = contributor_credit()
    reports = reports.filter(credit) if contributors else reports.exclude(credit)
    return list(reports.filter(status__in=('IN_REVIEW', 'RESOLVED')).values('submitter_name').annotate(
        bugs=Count('pk'), total=Count('pk'), resolved=Count('pk', filter=Q(status='RESOLVED')),
    ).order_by('-bugs', '-resolved', 'submitter_name')[:limit])
