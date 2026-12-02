"""
Discovery, search/alias matching, access gating, study lists, leaderboards,
and moderation workflows for PERPETUATE.
"""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Prefetch, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from django.utils.text import slugify

from accounts.demo import is_guest_demo
from perpetuate.models import (
    CourseOffering,
    ResourceAttachment,
    ResourceContribution,
    ResourceLike,
    ResourceReport,
    StudyList,
    StudyListItem,
    Subject,
    SubjectAlias,
    normalize_alias_key,
    normalize_course_code,
    normalize_title_key,
)


def user_has_full_perpetuate_access(request_or_user) -> bool:
    """
    Open read preview (top 10 most liked) is viewable by public & GUEST_DEMO;
    full search, pagination, offline downloads, liking, lists, and authoring
    require a non-GUEST_DEMO authenticated student (verified OR non-verified).
    """
    user = getattr(request_or_user, 'user', request_or_user)
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if not getattr(user, 'is_active', False) or getattr(user, 'is_deleted', False):
        return False
    if is_guest_demo(request_or_user):
        return False
    return True


def get_preview_top_ten_ids() -> list:
    """Return ordered PKs of the Top 10 most-liked active/flagged resources for preview mode."""
    return list(
        ResourceContribution.objects.filter(status__in=('ACTIVE', 'FLAGGED'))
        .order_by('-likes_count', '-created_at')
        .values_list('id', flat=True)[:10]
    )


def is_resource_in_preview_top_ten(resource_id) -> bool:
    """Return True iff resource_id belongs to the public/guest Top 10 most-liked preview deck."""
    return resource_id in get_preview_top_ten_ids()


def filter_subjects_by_scope(
    *,
    query: str = '',
    branch: str = '',
    study_year: str | int | None = None,
    semester: str | int | None = None,
    elective_only: bool = False,
):
    """Query active Subjects with alias resolution and optional branch/year/sem/elective filters."""
    qs = Subject.objects.filter(is_active=True)

    if elective_only:
        qs = qs.filter(is_elective=True)
        if branch and branch != 'ALL':
            qs = qs.filter(
                Q(offerings__branch=branch, offerings__semester__isnull=True)
                | Q(offerings__branch='ALL', offerings__semester__isnull=True)
            )
    else:
        if branch and branch != 'ALL':
            qs = qs.filter(
                Q(offerings__branch=branch)
                | Q(offerings__branch='ALL')
                | Q(course_kind='MISC')
            )
        if semester not in (None, ''):
            try:
                sem_int = int(semester)
                qs = qs.filter(offerings__semester=sem_int)
            except (TypeError, ValueError):
                pass
        elif study_year not in (None, ''):
            try:
                yr_int = int(study_year)
                qs = qs.filter(offerings__study_year=yr_int)
            except (TypeError, ValueError):
                pass

    q_clean = str(query or '').strip()
    if q_clean:
        norm_alias = normalize_alias_key(q_clean)
        norm_title = normalize_title_key(q_clean)
        norm_code = normalize_course_code(q_clean)
        q_filter = Q(title_normalized__icontains=norm_title)
        if norm_code:
            q_filter |= Q(code__icontains=norm_code)
        if norm_alias:
            q_filter |= Q(aliases__status='APPROVED', aliases__alias_normalized__icontains=norm_alias)
        q_filter |= Q(aliases__status='APPROVED', aliases__alias__icontains=q_clean)
        qs = qs.filter(q_filter)

    return qs.distinct().order_by('code', 'title')


def query_resources(
    *,
    search_query: str = '',
    branch: str = '',
    study_year: str = '',
    semester: str = '',
    scope_mode: str = '',
    contribution_type: str = '',
    exam_type: str = '',
    subject_id: str = '',
    sort_by: str = 'most_liked',
):
    """Build filtered and sorted ResourceContribution queryset of active items."""
    approved_aliases_qs = SubjectAlias.objects.filter(status='APPROVED').order_by('alias')
    qs = (
        ResourceContribution.objects.filter(status__in=('ACTIVE', 'FLAGGED'))
        .select_related('subject', 'contributor')
        .prefetch_related(
            Prefetch('attachments', queryset=ResourceAttachment.objects.select_related('stored_file').order_by('display_order', 'id')),
            Prefetch('subject__aliases', queryset=approved_aliases_qs),
        )
    )

    if scope_mode == 'electives':
        qs = qs.filter(is_elective=True)
    elif scope_mode == 'misc':
        qs = qs.filter(is_miscellaneous=True)
    elif scope_mode == 'core':
        qs = qs.filter(is_elective=False, is_miscellaneous=False)

    if branch and branch != 'ALL':
        qs = qs.filter(Q(branch=branch) | Q(branch='ALL'))

    if semester:
        try:
            qs = qs.filter(semester=int(semester))
        except (TypeError, ValueError):
            pass
    elif study_year:
        try:
            qs = qs.filter(study_year=int(study_year))
        except (TypeError, ValueError):
            pass

    if contribution_type:
        qs = qs.filter(contribution_type=contribution_type)
    if exam_type:
        qs = qs.filter(exam_type=exam_type)
    if subject_id:
        qs = qs.filter(subject_id=subject_id)

    q_clean = str(search_query or '').strip()
    if q_clean:
        norm_alias = normalize_alias_key(q_clean)
        norm_code = normalize_course_code(q_clean)
        q_filter = (
            Q(title__icontains=q_clean)
            | Q(description__icontains=q_clean)
            | Q(subject__title__icontains=q_clean)
            | Q(subject__aliases__status='APPROVED', subject__aliases__alias__icontains=q_clean)
        )
        if norm_code:
            q_filter |= Q(subject__code__icontains=norm_code)
        if norm_alias:
            q_filter |= Q(subject__aliases__status='APPROVED', subject__aliases__alias_normalized__icontains=norm_alias)
        qs = qs.filter(q_filter).distinct()

    if sort_by == 'newest':
        return qs.order_by('-created_at', '-likes_count')
    if sort_by == 'most_downloaded':
        return qs.order_by('-downloads_count', '-likes_count', '-created_at')
    return qs.order_by('-likes_count', '-created_at')


def toggle_resource_like(resource: ResourceContribution, user) -> tuple[bool, int]:
    """Toggle upvote for a signed-in student and sync denormalized likes_count transactionally."""
    with transaction.atomic():
        locked = ResourceContribution.objects.select_for_update().get(pk=resource.pk)
        like_qs = ResourceLike.objects.filter(resource=locked, user=user)
        if like_qs.exists():
            like_qs.delete()
            liked = False
        else:
            ResourceLike.objects.create(resource=locked, user=user)
            liked = True
        new_count = ResourceLike.objects.filter(resource=locked).count()
        locked.likes_count = new_count
        locked.save(update_fields=['likes_count'])
    return liked, new_count


def ensure_default_study_lists(user) -> list[StudyList]:
    """Ensure every student has built-in Starred and Read Later collections."""
    for kind, label, slg in (
        ('STARRED', 'Starred', 'starred'),
        ('READ_LATER', 'Read Later', 'read-later'),
    ):
        if not StudyList.objects.filter(owner=user, system_kind=kind).exists():
            StudyList.objects.get_or_create(
                owner=user,
                slug=slg,
                defaults={'name': label, 'system_kind': kind},
            )
    return list(StudyList.objects.filter(owner=user).annotate(items_count=Count('items')).order_by('system_kind', 'name'))


def create_custom_study_list(user, raw_name: str) -> StudyList:
    """Create a uniquely slugged custom StudyList for the user."""
    name = ' '.join(str(raw_name or '').split())
    if len(name) < 2:
        raise ValidationError('List name must be at least 2 characters long.')
    base_slug = slugify(name)[:84] or 'study-list'
    candidate = base_slug
    idx = 2
    while StudyList.objects.filter(owner=user, slug=candidate).exists():
        candidate = f'{base_slug[:78]}-{idx}'
        idx += 1
    return StudyList.objects.create(owner=user, name=name[:80], slug=candidate, system_kind='CUSTOM')


def toggle_study_list_membership(study_list: StudyList, resource: ResourceContribution) -> bool:
    """Add or remove a resource from the user's StudyList. Returns True if now saved."""
    existing = StudyListItem.objects.filter(study_list=study_list, resource=resource)
    if existing.exists():
        existing.delete()
        return False
    StudyListItem.objects.create(study_list=study_list, resource=resource)
    return True


def propose_subject_alias(user, subject: Subject, raw_alias: str) -> SubjectAlias:
    """
    Submit a new student-proposed alias for admin approval, enforcing strict
    global non-overlap across all subjects.
    """
    cleaned = ' '.join(str(raw_alias or '').split())
    norm_key = normalize_alias_key(cleaned)
    if len(norm_key) < 2:
        raise ValidationError('Alias must contain at least 2 letters or digits.')

    existing = SubjectAlias.objects.filter(alias_normalized=norm_key).select_related('subject').first()
    if existing is not None:
        if existing.subject_id == subject.id:
            if existing.status == 'APPROVED':
                raise ValidationError(f"Alias '{existing.alias}' is already active for {subject.code}.")
            if existing.status == 'PENDING':
                raise ValidationError(f"Alias '{existing.alias}' is already awaiting admin review for {subject.code}.")
            # Allow re-proposing if previously rejected
            existing.alias = cleaned
            existing.status = 'PENDING'
            existing.proposed_by = user
            existing.reviewed_by = None
            existing.reviewed_at = None
            existing.save()
            return existing
        raise ValidationError(
            f"Alias '{cleaned}' overlaps with an existing alias for {existing.subject.code} ({existing.subject.title})."
        )

    try:
        return SubjectAlias.objects.create(
            subject=subject,
            alias=cleaned,
            alias_normalized=norm_key,
            status='PENDING',
            proposed_by=user,
        )
    except IntegrityError as exc:
        raise ValidationError('That alias already exists for another subject.') from exc


def get_trailblazers_leaderboard(limit: int = 25) -> list[dict]:
    """
    Individual Hall of Fame: ranks named student contributors (excluding anonymous submissions
    and GUEST_DEMO) by active uploads, likes earned, and downloads.
    """
    rows = (
        ResourceContribution.objects.filter(
            status='ACTIVE',
            is_anonymous=False,
            contributor__isnull=False,
        )
        .exclude(contributor__username='GUEST_DEMO')
        .values(
            'contributor_id',
            'contributor__first_name',
            'contributor__last_name',
            'contributor__enrollment_number',
            'contributor__branch',
            'contributor_joining_year',
        )
        .annotate(
            total_uploads=Count('id'),
            total_likes=Coalesce(Sum('likes_count'), 0),
            total_downloads=Coalesce(Sum('downloads_count'), 0),
            pyq_count=Count('id', filter=Q(contribution_type='PYQ')),
            notes_count=Count('id', filter=Q(contribution_type='NOTES')),
        )
        .order_by('-total_uploads', '-total_likes', '-total_downloads', 'contributor__enrollment_number')[:limit]
    )
    results = []
    for idx, row in enumerate(rows, start=1):
        full_name = f"{row['contributor__first_name']} {row['contributor__last_name']}".strip()
        results.append({
            'rank': idx,
            'contributor_id': row['contributor_id'],
            'display_name': full_name or row['contributor__enrollment_number'],
            'enrollment_number': row['contributor__enrollment_number'],
            'branch': row['contributor__branch'] or 'NIT',
            'joining_year': row['contributor_joining_year'],
            'total_uploads': row['total_uploads'],
            'total_likes': row['total_likes'],
            'total_downloads': row['total_downloads'],
            'pyq_count': row['pyq_count'],
            'notes_count': row['notes_count'],
        })
    return results


def get_batch_footprint_summary() -> list[dict]:
    """
    Year-wise senior batch tally: explicitly includes anonymous contributions in batch totals
    so cohorts receive credit for anonymous footprints without revealing student identity.
    """
    return list(
        ResourceContribution.objects.filter(
            status='ACTIVE',
            contributor_joining_year__isnull=False,
        )
        .values('contributor_joining_year')
        .annotate(
            total_uploads=Count('id'),
            anonymous_uploads=Count('id', filter=Q(is_anonymous=True)),
            named_uploads=Count('id', filter=Q(is_anonymous=False)),
            total_likes=Coalesce(Sum('likes_count'), 0),
        )
        .order_by('-contributor_joining_year')
    )


def recategorize_misc_resource(
    *,
    resource: ResourceContribution,
    subject: Subject,
    branch: str,
    semester: int | None,
    admin_user,
) -> ResourceContribution:
    """Move a Miscellaneous resource into a canonical subject + scope and resolve related WRONG_TAG reports."""
    with transaction.atomic():
        resource.subject = subject
        resource.branch = branch
        if subject.course_kind == 'MISC':
            resource.is_miscellaneous = True
            resource.is_elective = False
            resource.semester = None
        elif subject.is_elective:
            resource.is_miscellaneous = False
            resource.is_elective = True
            resource.semester = None
        else:
            resource.is_miscellaneous = False
            resource.is_elective = False
            resource.semester = semester
        resource.moderated_by = admin_user
        resource.moderated_at = timezone.now()
        resource.moderation_note = f'Categorized into {subject.code} by {admin_user.enrollment_number}'
        resource.save()
        ResourceReport.objects.filter(resource=resource, status='OPEN', reason='WRONG_TAG').update(
            status='RESOLVED',
            resolved_by=admin_user,
            resolved_at=timezone.now(),
            resolution_note=f'Re-categorized into {subject.code}',
        )
    return resource


def submit_resource_report(resource: ResourceContribution, reporter, reason: str, details: str) -> ResourceReport:
    """Create or reopen a student report on an illicit/miscategorized resource."""
    report, created = ResourceReport.objects.get_or_create(
        resource=resource,
        reporter=reporter,
        defaults={'reason': reason, 'details': details.strip()},
    )
    if not created:
        if report.status == 'OPEN':
            raise ValidationError('You already have an open report on this resource.')
        report.reason = reason
        report.details = details.strip()
        report.status = 'OPEN'
        report.resolved_by = None
        report.resolved_at = None
        report.resolution_note = ''
        report.save()
    return report
