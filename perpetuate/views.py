"""Web views for PERPETUATE academic archive, study lists, leaderboard, uploads, and moderation."""

import os
from urllib.parse import quote

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.demo import is_guest_demo
from accounts.models import log_audit_event
from perpetuate.forms import (
    AliasProposalForm,
    MiscRecategorizeForm,
    ResourceReportForm,
    ResourceSubmissionForm,
    StudyListCreateForm,
)
from perpetuate.models import (
    BRANCH_CHOICES,
    CONTRIBUTION_TYPE_CHOICES,
    EXAM_TYPE_CHOICES,
    ResourceAttachment,
    ResourceContribution,
    ResourceLike,
    ResourceReport,
    StudyList,
    StudyListItem,
    Subject,
    SubjectAlias,
    extract_joining_year_from_user,
)
from perpetuate.services.catalog_service import (
    create_custom_study_list,
    ensure_default_study_lists,
    filter_subjects_by_scope,
    get_batch_footprint_summary,
    get_trailblazers_leaderboard,
    propose_subject_alias,
    query_resources,
    recategorize_misc_resource,
    submit_resource_report,
    toggle_resource_like,
    toggle_study_list_membership,
    user_has_full_perpetuate_access,
)
from perpetuate.services.upload_service import (
    PERPETUATE_MAX_FILE_MB,
    PERPETUATE_MAX_FILES_PER_UPLOAD,
    attach_validated_files_to_resource,
    validate_perpetuate_file_batch,
)

SORT_CHOICES = [
    ('most_liked', 'Most Liked'),
    ('newest', 'Newest First'),
    ('most_downloaded', 'Most Downloaded'),
]


def _lure_redirect(request, message: str | None = None):
    """Redirect logged-out or GUEST_DEMO users with a crisp conversion prompt."""
    default_msg = (
        "Guest Demo Mode previews the top 10 most-liked resources. Sign up or sign in as an NIT Srinagar student "
        "to search, download, save lists, or contribute."
        if is_guest_demo(request)
        else "Sign in or register as an NIT Srinagar student to search, view all materials, download files, or contribute."
    )
    msg = message or default_msg
    if request.headers.get('HX-Request') == 'true':
        messages.info(request, msg)
        resp = HttpResponse(status=200)
        resp['HX-Redirect'] = f"{reverse('login')}?next={quote(request.get_full_path(), safe='/')}"
        return resp
    if 'application/json' in request.headers.get('Accept', ''):
        return JsonResponse({'status': 'error', 'code': 'AUTH_REQUIRED', 'error': msg}, status=403)
    messages.info(request, msg)
    next_url = quote(request.get_full_path(), safe='/')
    return redirect(f"{reverse('login')}?next={next_url}")


def _build_archive_context(request, has_full_access: bool) -> dict:
    total_active_count = ResourceContribution.objects.filter(status='ACTIVE').count()
    total_subjects_count = Subject.objects.filter(is_active=True).exclude(course_kind='MISC').count()

    if not has_full_access:
        # Strict public/demo lure: top 10 by default popularity only, ignoring search/filter params.
        attempted_unlock = any(
            bool(request.GET.get(k))
            for k in ('q', 'branch', 'year', 'sem', 'mode', 'type', 'exam', 'sort', 'page')
        )
        top_ten = list(query_resources(sort_by='most_liked')[:10])
        return {
            'has_full_access': False,
            'is_demo_visitor': is_guest_demo(request),
            'attempted_unlock': attempted_unlock,
            'resources': top_ten,
            'page_obj': None,
            'total_active_count': total_active_count,
            'total_subjects_count': total_subjects_count,
            'liked_ids': set(),
            'starred_ids': set(),
            'user_lists': [],
            'saved_resource_map': {},
            'search_query': '',
            'selected_branch': '',
            'selected_year': '',
            'selected_sem': '',
            'selected_mode': '',
            'selected_type': '',
            'selected_exam': '',
            'selected_sort': 'most_liked',
            'branch_choices': BRANCH_CHOICES,
            'type_choices': CONTRIBUTION_TYPE_CHOICES,
            'exam_choices': EXAM_TYPE_CHOICES,
            'sort_choices': SORT_CHOICES,
        }

    q = (request.GET.get('q') or '').strip()
    branch = (request.GET.get('branch') or '').strip().upper()
    year = (request.GET.get('year') or '').strip()
    sem = (request.GET.get('sem') or '').strip()
    mode = (request.GET.get('mode') or '').strip().lower()
    ctype = (request.GET.get('type') or '').strip().upper()
    exam = (request.GET.get('exam') or '').strip().upper()
    subject_id = (request.GET.get('subject') or '').strip()
    sort_by = (request.GET.get('sort') or 'most_liked').strip().lower()
    if sort_by not in ('most_liked', 'newest', 'most_downloaded'):
        sort_by = 'most_liked'

    qs = query_resources(
        search_query=q,
        branch=branch,
        study_year=year,
        semester=sem,
        scope_mode=mode,
        contribution_type=ctype,
        exam_type=exam,
        subject_id=subject_id,
        sort_by=sort_by,
    )

    paginator = Paginator(qs, 18)
    page_obj = paginator.get_page(request.GET.get('page', 1))
    resources = list(page_obj.object_list)
    visible_ids = [r.pk for r in resources]

    liked_ids = set(
        ResourceLike.objects.filter(user=request.user, resource_id__in=visible_ids).values_list('resource_id', flat=True)
    )
    user_lists = ensure_default_study_lists(request.user)
    saved_pairs = StudyListItem.objects.filter(
        study_list__owner=request.user,
        resource_id__in=visible_ids,
    ).values_list('resource_id', 'study_list_id', 'study_list__system_kind')
    saved_resource_map: dict = {}
    starred_ids: set = set()
    for res_id, list_id, sys_kind in saved_pairs:
        saved_resource_map.setdefault(res_id, set()).add(list_id)
        if sys_kind == 'STARRED':
            starred_ids.add(res_id)

    return {
        'has_full_access': True,
        'is_demo_visitor': False,
        'attempted_unlock': False,
        'resources': resources,
        'page_obj': page_obj,
        'total_active_count': total_active_count,
        'total_subjects_count': total_subjects_count,
        'liked_ids': liked_ids,
        'starred_ids': starred_ids,
        'user_lists': user_lists,
        'saved_resource_map': saved_resource_map,
        'search_query': q,
        'selected_branch': branch,
        'selected_year': year,
        'selected_sem': sem,
        'selected_mode': mode,
        'selected_type': ctype,
        'selected_exam': exam,
        'selected_subject': subject_id,
        'selected_sort': sort_by,
        'branch_choices': BRANCH_CHOICES,
        'type_choices': CONTRIBUTION_TYPE_CHOICES,
        'exam_choices': EXAM_TYPE_CHOICES,
        'sort_choices': SORT_CHOICES,
    }


def archive_index_view(request):
    """Main PERPETUATE archive view (public Top-10 showcase; full filters/search for students)."""
    has_full = user_has_full_perpetuate_access(request)
    ctx = _build_archive_context(request, has_full)

    if not has_full and ctx['attempted_unlock'] and request.headers.get('HX-Request') == 'true':
        return _lure_redirect(request)

    if request.headers.get('HX-Request') == 'true' and has_full:
        return render(request, 'perpetuate/partials/resource_results.html', ctx)

    if request.user.is_staff:
        ctx['pending_moderation_count'] = (
            SubjectAlias.objects.filter(status='PENDING').count()
            + ResourceReport.objects.filter(status='OPEN').count()
            + ResourceContribution.objects.filter(status__in=('ACTIVE', 'FLAGGED'), is_miscellaneous=True).count()
        )
    return render(request, 'perpetuate/archive_index.html', ctx)


def subject_options_partial(request):
    """Cascading HTMX endpoint returning canonical subjects filtered by branch, sem, or elective mode."""
    if not user_has_full_perpetuate_access(request):
        return _lure_redirect(request)

    scope_cat = (request.GET.get('scope_category') or '').strip().upper()
    branch = (request.GET.get('branch') or '').strip().upper()
    semester = (request.GET.get('semester') or '').strip()
    query = (request.GET.get('q') or '').strip()

    if scope_cat == 'MISC':
        subjects = Subject.objects.filter(course_kind='MISC', is_active=True)
    else:
        subjects = filter_subjects_by_scope(
            query=query,
            branch=branch,
            semester=semester if scope_cat != 'ELECTIVE' else None,
            elective_only=(scope_cat == 'ELECTIVE'),
        )
    return render(request, 'perpetuate/partials/subject_options.html', {'subjects': subjects})


def contribute_resource_view(request):
    """Allow verified and non-verified students (excluding GUEST_DEMO) to contribute footprints."""
    if not user_has_full_perpetuate_access(request):
        return _lure_redirect(
            request,
            'Sign up or sign in as a student to contribute PYQs, notes, or Google Drive archives.',
        )

    if request.method == 'POST':
        form = ResourceSubmissionForm(request.POST)
        uploaded_files = request.FILES.getlist('attachments')
        if form.is_valid():
            gdrive_url = form.cleaned_data.get('external_gdrive_url', '')
            if not uploaded_files and not gdrive_url:
                form.add_error(
                    None,
                    'Attach at least one file (PDF, image, ZIP, or TXT) or provide a Google Drive link.',
                )
            else:
                batch_ok, batch_err, validated = validate_perpetuate_file_batch(uploaded_files)
                if not batch_ok:
                    form.add_error(None, batch_err)
                else:
                    with transaction.atomic():
                        resource = form.save(commit=False)
                        resource.semester = form.cleaned_data['resolved_semester']
                        resource.is_elective = form.cleaned_data['resolved_is_elective']
                        resource.is_miscellaneous = form.cleaned_data['resolved_is_miscellaneous']
                        resource.contributor = request.user
                        resource.contributor_joining_year = extract_joining_year_from_user(request.user)
                        resource.status = 'ACTIVE'
                        resource.save()

                        attached_count, deduped_count = attach_validated_files_to_resource(
                            resource=resource,
                            validated_files=validated,
                        )

                    log_audit_event(
                        event_type='PERPETUATE_CONTRIBUTION_CREATED',
                        actor_enrollment=request.user.enrollment_number,
                        description=(
                            f"Uploaded '{resource.title}' ({resource.subject.code}) with "
                            f"{attached_count} file(s), {deduped_count} SHA-256 reused."
                        ),
                    )
                    dedupe_note = (
                        f" ({deduped_count} duplicate file{'s' if deduped_count != 1 else ''} linked via SHA-256 without re-storing)"
                        if deduped_count
                        else ''
                    )
                    messages.success(
                        request,
                        f"Your footprint '{resource.title}' is live in PERPETUATE!{dedupe_note}",
                    )
                    return redirect('perpetuate:resource_detail', resource_id=resource.id)
    else:
        initial = {}
        if getattr(request.user, 'branch', ''):
            initial['branch'] = request.user.branch
        form = ResourceSubmissionForm(initial=initial)

    return render(
        request,
        'perpetuate/contribute.html',
        {
            'form': form,
            'max_file_mb': PERPETUATE_MAX_FILE_MB,
            'max_files': PERPETUATE_MAX_FILES_PER_UPLOAD,
        },
    )


def resource_detail_view(request, resource_id):
    """Full viewer & download page for an individual contribution (requires student auth)."""
    if not user_has_full_perpetuate_access(request):
        return _lure_redirect(request)

    resource = get_object_or_404(
        ResourceContribution.objects.select_related('subject', 'contributor', 'moderated_by')
        .prefetch_related('attachments__stored_file', 'subject__aliases'),
        pk=resource_id,
    )
    if resource.status == 'REMOVED' and not request.user.is_staff:
        raise Http404('This contribution has been removed by an administrator.')

    is_liked = ResourceLike.objects.filter(resource=resource, user=request.user).exists()
    user_lists = ensure_default_study_lists(request.user)
    saved_list_ids = set(
        StudyListItem.objects.filter(study_list__owner=request.user, resource=resource).values_list(
            'study_list_id', flat=True
        )
    )
    report_form = ResourceReportForm()
    misc_form = (
        MiscRecategorizeForm(initial={'branch': resource.branch})
        if request.user.is_staff
        else None
    )

    return render(
        request,
        'perpetuate/resource_detail.html',
        {
            'resource': resource,
            'is_liked': is_liked,
            'user_lists': user_lists,
            'saved_list_ids': saved_list_ids,
            'report_form': report_form,
            'misc_form': misc_form,
            'approved_aliases': resource.subject.aliases.filter(status='APPROVED'),
        },
    )


def download_attachment_view(request, attachment_id):
    """Protected file stream enforcing student login, non-guest access, and standardized filename."""
    if not user_has_full_perpetuate_access(request):
        return _lure_redirect(request)

    att = get_object_or_404(
        ResourceAttachment.objects.select_related('resource', 'stored_file'),
        pk=attachment_id,
    )
    if att.resource.status == 'REMOVED' and not request.user.is_staff:
        raise Http404('Attachment unavailable.')

    inline = request.GET.get('inline') == '1' and (att.is_image or att.is_pdf or att.is_text)
    if not inline:
        ResourceContribution.objects.filter(pk=att.resource_id).update(downloads_count=F('downloads_count') + 1)

    try:
        file_handle = att.stored_file.file.open('rb')
    except FileNotFoundError as exc:
        raise Http404('Stored file missing on disk.') from exc

    content_type = att.stored_file.mime_type or 'application/octet-stream'
    response = FileResponse(
        file_handle,
        as_attachment=not inline,
        filename=att.standardized_filename,
        content_type=content_type,
    )
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@require_POST
def toggle_like_view(request, resource_id):
    """Upvote/un-upvote a contribution (drives Most-Liked ordering)."""
    if not user_has_full_perpetuate_access(request):
        return _lure_redirect(request)

    resource = get_object_or_404(ResourceContribution, pk=resource_id)
    if resource.status == 'REMOVED':
        raise Http404('Resource unavailable.')

    liked, new_count = toggle_resource_like(resource, request.user)
    if request.headers.get('HX-Request') == 'true':
        return render(
            request,
            'perpetuate/partials/like_button.html',
            {'resource_id': resource.pk, 'likes_count': new_count, 'is_liked': liked},
        )
    if 'application/json' in request.headers.get('Accept', ''):
        return JsonResponse({'status': 'ok', 'liked': liked, 'likes_count': new_count})
    return redirect(request.POST.get('next') or reverse('perpetuate:resource_detail', args=[resource.pk]))


def study_lists_view(request):
    """Manage Starred, Read Later, and custom collections."""
    if not user_has_full_perpetuate_access(request):
        return _lure_redirect(request, 'Sign in to create study lists, star materials, and curate exam folders.')

    user_lists = ensure_default_study_lists(request.user)
    selected_list_id = request.GET.get('list')
    active_list = None
    if selected_list_id:
        active_list = next((lst for lst in user_lists if str(lst.id) == selected_list_id), None)
    if active_list is None and user_lists:
        active_list = user_lists[0]

    items = []
    if active_list is not None:
        items = list(
            StudyListItem.objects.filter(
                study_list=active_list,
                resource__status__in=('ACTIVE', 'FLAGGED'),
            )
            .select_related('resource__subject', 'resource__contributor')
            .prefetch_related('resource__attachments__stored_file')
        )

    return render(
        request,
        'perpetuate/study_lists.html',
        {
            'user_lists': user_lists,
            'active_list': active_list,
            'items': items,
            'create_form': StudyListCreateForm(),
        },
    )


@require_POST
def create_study_list_view(request):
    if not user_has_full_perpetuate_access(request):
        return _lure_redirect(request)

    form = StudyListCreateForm(request.POST)
    if form.is_valid():
        try:
            new_list = create_custom_study_list(request.user, form.cleaned_data['name'])
            messages.success(request, f"Created study list '{new_list.name}'.")
            return redirect(f"{reverse('perpetuate:study_lists')}?list={new_list.id}")
        except ValidationError as exc:
            messages.error(request, exc.message)
    else:
        messages.error(request, 'Please enter a valid list name (2-80 characters).')
    return redirect('perpetuate:study_lists')


@require_POST
def delete_study_list_view(request, list_id):
    if not user_has_full_perpetuate_access(request):
        return _lure_redirect(request)

    study_list = get_object_or_404(StudyList, pk=list_id, owner=request.user)
    if study_list.system_kind != 'CUSTOM':
        messages.warning(request, 'Built-in Starred and Read Later lists cannot be deleted.')
    else:
        name = study_list.name
        study_list.delete()
        messages.success(request, f"Deleted study list '{name}'.")
    return redirect('perpetuate:study_lists')


@require_POST
def toggle_list_item_view(request, resource_id):
    """Toggle membership in Starred, Read Later, or any custom study list."""
    if not user_has_full_perpetuate_access(request):
        return _lure_redirect(request)

    resource = get_object_or_404(ResourceContribution, pk=resource_id)
    if resource.status == 'REMOVED':
        raise Http404('Resource unavailable.')

    ensure_default_study_lists(request.user)
    list_id = request.POST.get('list_id')
    system_kind = request.POST.get('system_kind')
    if list_id:
        target_list = get_object_or_404(StudyList, pk=list_id, owner=request.user)
    elif system_kind in ('STARRED', 'READ_LATER'):
        target_list = get_object_or_404(StudyList, owner=request.user, system_kind=system_kind)
    else:
        return redirect('perpetuate:resource_detail', resource_id=resource.pk)

    saved = toggle_study_list_membership(target_list, resource)
    if 'application/json' in request.headers.get('Accept', ''):
        return JsonResponse({'status': 'ok', 'saved': saved, 'list_id': str(target_list.id)})
    messages.success(
        request,
        f"{'Saved to' if saved else 'Removed from'} '{target_list.name}'.",
    )
    return redirect(request.POST.get('next') or reverse('perpetuate:resource_detail', args=[resource.pk]))


def trailblazers_view(request):
    """Hall of Fame: named senior Trailblazers (excluding anonymous) + Batch-year footprint tally."""
    trailblazers = get_trailblazers_leaderboard(limit=30)
    batch_stats = get_batch_footprint_summary()
    total_active = ResourceContribution.objects.filter(status='ACTIVE').count()
    total_anon = ResourceContribution.objects.filter(status='ACTIVE', is_anonymous=True).count()
    return render(
        request,
        'perpetuate/trailblazers.html',
        {
            'trailblazers': trailblazers,
            'batch_stats': batch_stats,
            'total_active': total_active,
            'total_anon': total_anon,
            'has_full_access': user_has_full_perpetuate_access(request),
        },
    )


def propose_alias_view(request):
    """Students can contribute colloquial aliases (pending admin approval, non-overlapping)."""
    if not user_has_full_perpetuate_access(request):
        return _lure_redirect(request, 'Sign in as a student to propose or browse course alias mappings.')

    if request.method == 'POST':
        form = AliasProposalForm(request.POST)
        if form.is_valid():
            try:
                alias_obj = propose_subject_alias(
                    request.user,
                    form.cleaned_data['subject'],
                    form.cleaned_data['alias'],
                )
                messages.success(
                    request,
                    f"Submitted alias '{alias_obj.alias}' -> {alias_obj.subject.code} for admin review.",
                )
                return redirect('perpetuate:propose_alias')
            except ValidationError as exc:
                form.add_error('alias', exc.message)
    else:
        form = AliasProposalForm()

    approved_aliases = SubjectAlias.objects.filter(status='APPROVED').select_related('subject').order_by('alias')
    my_proposals = SubjectAlias.objects.filter(proposed_by=request.user).select_related('subject').order_by('-created_at')
    return render(
        request,
        'perpetuate/propose_alias.html',
        {
            'form': form,
            'approved_aliases': approved_aliases,
            'my_proposals': my_proposals,
        },
    )


@require_POST
def report_resource_view(request, resource_id):
    """Allow students to report illicit, copyright, or miscategorized submissions."""
    if not user_has_full_perpetuate_access(request):
        return _lure_redirect(request)

    resource = get_object_or_404(ResourceContribution, pk=resource_id)
    if resource.status == 'REMOVED':
        raise Http404('Resource already removed.')

    form = ResourceReportForm(request.POST)
    if form.is_valid():
        try:
            report = submit_resource_report(
                resource,
                request.user,
                form.cleaned_data['reason'],
                form.cleaned_data.get('details', ''),
            )
            open_reports_count = ResourceReport.objects.filter(resource=resource, status='OPEN').count()
            if open_reports_count >= 3 and resource.status == 'ACTIVE':
                resource.status = 'FLAGGED'
                resource.save(update_fields=['status'])
            log_audit_event(
                event_type='PERPETUATE_RESOURCE_REPORTED',
                actor_enrollment=request.user.enrollment_number,
                description=f"Reported PERPETUATE resource {resource.id} ({report.reason}).",
            )
            messages.success(request, 'Report submitted. Campus Nexus moderators will review it promptly.')
        except ValidationError as exc:
            messages.info(request, exc.message)
    else:
        messages.error(request, 'Please select a valid report reason.')
    return redirect('perpetuate:resource_detail', resource_id=resource.pk)


def moderation_dashboard_view(request):
    """Staff moderation queue for Alias approvals, Misc recategorization, and Takedown reports."""
    if not request.user.is_authenticated or not request.user.is_staff:
        messages.error(request, 'Administrator authorization required.')
        return redirect('perpetuate:archive_index')

    pending_aliases = SubjectAlias.objects.filter(status='PENDING').select_related('subject', 'proposed_by')
    misc_resources = (
        ResourceContribution.objects.filter(status__in=('ACTIVE', 'FLAGGED'), is_miscellaneous=True)
        .select_related('subject', 'contributor')
        .order_by('-created_at')
    )
    open_reports = (
        ResourceReport.objects.filter(status='OPEN')
        .select_related('resource__subject', 'reporter')
        .order_by('-created_at')
    )
    return render(
        request,
        'perpetuate/moderation.html',
        {
            'pending_aliases': pending_aliases,
            'misc_resources': misc_resources,
            'open_reports': open_reports,
            'misc_form': MiscRecategorizeForm(),
            'subjects': Subject.objects.filter(is_active=True).exclude(course_kind='MISC').order_by('code', 'title'),
            'branch_choices': BRANCH_CHOICES,
        },
    )


@require_POST
def moderation_action_view(request):
    """Handle staff moderation POST actions safely inside PERPETUATE."""
    if not request.user.is_authenticated or not request.user.is_staff:
        messages.error(request, 'Administrator authorization required.')
        return redirect('perpetuate:archive_index')

    action = request.POST.get('action', '')
    now = timezone.now()

    if action in ('approve_alias', 'reject_alias'):
        alias_obj = get_object_or_404(SubjectAlias, pk=request.POST.get('alias_id'))
        alias_obj.status = 'APPROVED' if action == 'approve_alias' else 'REJECTED'
        alias_obj.reviewed_by = request.user
        alias_obj.reviewed_at = now
        alias_obj.save(update_fields=['status', 'reviewed_by', 'reviewed_at'])
        messages.success(request, f"Alias '{alias_obj.alias}' marked {alias_obj.status}.")

    elif action == 'recategorize_misc':
        resource = get_object_or_404(ResourceContribution, pk=request.POST.get('resource_id'))
        form = MiscRecategorizeForm(request.POST)
        if form.is_valid():
            sem_val = int(form.cleaned_data['semester']) if form.cleaned_data.get('semester') else None
            recategorize_misc_resource(
                resource=resource,
                subject=form.cleaned_data['subject'],
                branch=form.cleaned_data['branch'],
                semester=sem_val,
                admin_user=request.user,
            )
            messages.success(request, f"Moved '{resource.title}' into {form.cleaned_data['subject'].code}.")
        else:
            messages.error(request, 'Select a valid canonical subject and branch.')

    elif action in ('takedown_resource', 'dismiss_report'):
        report = get_object_or_404(ResourceReport, pk=request.POST.get('report_id'))
        note = (request.POST.get('resolution_note') or '').strip()[:280]
        if action == 'takedown_resource':
            report.status = 'TAKEDOWN'
            report.resource.status = 'REMOVED'
            report.resource.moderated_by = request.user
            report.resource.moderated_at = now
            report.resource.moderation_note = note or f'Removed after {report.get_reason_display()}'
            report.resource.save(update_fields=['status', 'moderated_by', 'moderated_at', 'moderation_note'])
            ResourceReport.objects.filter(resource=report.resource, status='OPEN').exclude(pk=report.pk).update(
                status='TAKEDOWN',
                resolved_by=request.user,
                resolved_at=now,
                resolution_note='Resource taken down by admin.',
            )
            messages.warning(request, f"Took down '{report.resource.title}'.")
        else:
            report.status = 'RESOLVED'
            if report.resource.status == 'FLAGGED' and not ResourceReport.objects.filter(
                resource=report.resource, status='OPEN'
            ).exclude(pk=report.pk).exists():
                report.resource.status = 'ACTIVE'
                report.resource.save(update_fields=['status'])
            messages.info(request, 'Report dismissed and resource kept active.')
        report.resolved_by = request.user
        report.resolved_at = now
        report.resolution_note = note
        report.save(update_fields=['status', 'resolved_by', 'resolved_at', 'resolution_note'])

    return redirect('perpetuate:moderation')
