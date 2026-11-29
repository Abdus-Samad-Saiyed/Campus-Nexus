from datetime import datetime
from decimal import Decimal, InvalidOperation
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from psycopg.types.range import Range

from accounts.models import User
from campus.api.auth import api_auth_required, get_api_user, json_error, json_success, parse_json_body
from accommodate.exceptions import (
    ApplicationStateError,
    CapacityRequiredError,
    GroupStateError,
    OverlapConflictError,
    PermissionDeniedError as AccommodatePermissionDenied,
)
from accommodate.models import (
    AccommodationGroup,
    AccommodationJoinApplication,
    AccommodationMembership,
    AccommodationReputationSnapshot,
    AccommodationStayLocation,
    AdmissionMode,
    CostBasis,
    GroupStatus,
    MembershipStatus,
    RecruitmentStatus,
)
from accommodate.selectors.application_selectors import get_group_inbox
from accommodate.selectors.group_selectors import (
    get_active_cities,
    get_group_detail,
    get_popular_stays,
    search_groups,
)
from accommodate.services.admission_service import approve_manual
from accommodate.services.application_service import (
    reject_application,
    submit_application,
    withdraw_application,
)
from accommodate.services.group_service import (
    create_group,
    set_admission_mode,
    toggle_recruitment,
    update_group_details,
    update_member_limit,
)
from accommodate.services.membership_service import leave_group, update_planned_stay
from .serializers import (
    serialize_application,
    serialize_group_detail,
    serialize_group_summary,
    serialize_membership,
    serialize_reputation_snapshot,
    serialize_stay_location,
)


from coordinate.policies import is_verified_student


def _get_verified_api_user(request: HttpRequest):
    """Return authenticated, active, verified non-demo API user or None."""
    user = get_api_user(request)
    if not user:
        return None
    if user.is_staff or user.is_superuser or is_verified_student(user):
        return user
    return None


def _enforce_csrf_for_cookie_mutation(request: HttpRequest):
    """Require valid CSRF token on mutating requests unless Bearer/Token auth was supplied."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    auth_header = request.headers.get("Authorization", "") or request.META.get("HTTP_AUTHORIZATION", "")
    parts = auth_header.split()
    if len(parts) == 2 and parts[0].lower() in ("bearer", "token"):
        return None
    if getattr(request, "_dont_enforce_csrf_checks", False):
        return None
    from django.middleware.csrf import CsrfViewMiddleware
    reason = CsrfViewMiddleware(lambda r: None).process_view(request, lambda r: None, (), {})
    if reason is not None:
        return json_error("CSRF verification failed.", status=403, code="CSRF_FAILED")
    return None


@require_GET
def api_cities(request: HttpRequest) -> JsonResponse:
    """Return active destination cities with recruiting group counts."""
    cities = get_active_cities()
    return json_success({"cities": cities})


@require_GET
def api_popular_stays(request: HttpRequest) -> JsonResponse:
    """Return top seeded and frequently used student stay locations."""
    city = request.GET.get("city", "").strip() or None
    try:
        limit = min(max(int(request.GET.get("limit", 15)), 1), 50)
    except (ValueError, TypeError):
        return json_error("limit must be a valid integer.", status=400, code="INVALID_QUERY")
    stays = get_popular_stays(city=city, limit=limit)
    return json_success({"stays": [serialize_stay_location(s) for s in stays]})


@csrf_exempt
@require_http_methods(["GET", "POST"])
def api_groups_list_create(request: HttpRequest) -> JsonResponse:
    """GET: Search accommodation groups. POST: Form a new accommodation group."""
    raw_user = get_api_user(request)
    if not raw_user:
        return json_error("Authentication required.", status=401, code="AUTH_REQUIRED")
    user = _get_verified_api_user(request)
    if not user:
        return json_error("Verified student account required.", status=403, code="VERIFICATION_REQUIRED")

    if request.method == "GET":
        city = request.GET.get("city", "").strip() or None
        location = request.GET.get("location", "").strip() or None
        q = request.GET.get("q", "").strip() or None
        has_slots_val = request.GET.get("has_slots", "").strip()
        has_slots = True if has_slots_val in ["1", "true", "True"] else None
        mode = request.GET.get("mode", "").strip()
        admission_mode = mode if mode in [AdmissionMode.MANUAL, AdmissionMode.AUTO] else None

        try:
            limit = min(max(int(request.GET.get("limit", 20)), 1), 50)
            page = max(int(request.GET.get("page", 1)), 1)
        except (ValueError, TypeError):
            return json_error("limit and page must be valid integers.", status=400, code="INVALID_QUERY")
        offset = (page - 1) * limit

        groups, total_count = search_groups(
            city=city,
            location=location,
            q=q,
            has_slots=has_slots,
            admission_mode=admission_mode,
            limit=limit,
            offset=offset,
        )

        return json_success({
            "groups": [serialize_group_summary(g) for g in groups],
            "total_count": total_count,
            "page": page,
            "limit": limit,
        })

    # POST: Create group
    csrf_err = _enforce_csrf_for_cookie_mutation(request)
    if csrf_err:
        return csrf_err

    body, err = parse_json_body(request)
    if err:
        return err

    title = body.get("title", "").strip()
    destination_city = body.get("destination_city", "").strip()
    location_within_city = body.get("location_within_city", "").strip()
    raw_start = body.get("start_date")
    raw_end = body.get("end_date")
    start_str = raw_start.strip() if isinstance(raw_start, str) else ""
    end_str = raw_end.strip() if isinstance(raw_end, str) else ""

    if not title or not destination_city or not location_within_city or not start_str or not end_str:
        return json_error("title, destination_city, location_within_city, start_date, and end_date are required.")

    try:
        start_d = datetime.strptime(start_str, "%Y-%m-%d").date()
        end_d = datetime.strptime(end_str, "%Y-%m-%d").date()
        if end_d <= start_d:
            return json_error("end_date must be strictly after start_date.")
        planned_stay = Range(start_d, end_d, bounds="[]")
    except ValueError:
        return json_error("Dates must be in YYYY-MM-DD format.")

    lodging_name = body.get("lodging_name", "").strip()
    maps_url = body.get("maps_url", "").strip()
    description = body.get("description", "").strip()
    member_limit = body.get("member_limit")
    if member_limit is not None:
        try:
            member_limit = int(member_limit)
            if member_limit < 1:
                return json_error("member_limit must be >= 1.")
        except (ValueError, TypeError):
            return json_error("member_limit must be an integer or null.")

    admission_mode = body.get("admission_mode", AdmissionMode.MANUAL)
    stay_location_id = body.get("stay_location_id")

    estimated_cost = None
    cost_val = body.get("estimated_cost_amount")
    if cost_val is not None:
        try:
            estimated_cost = Decimal(str(cost_val))
        except (InvalidOperation, ValueError):
            return json_error("Invalid estimated_cost_amount.")

    cost_basis = body.get("estimated_cost_basis")
    cost_note = body.get("cost_note", "").strip()

    try:
        group = create_group(
            creator=user,
            title=title,
            destination_city=destination_city,
            location_within_city=location_within_city,
            creator_planned_stay=planned_stay,
            lodging_name=lodging_name,
            maps_url=maps_url,
            description=description,
            member_limit=member_limit,
            admission_mode=admission_mode,
            stay_location_id=stay_location_id,
            estimated_cost_amount=estimated_cost,
            estimated_cost_basis=cost_basis,
            cost_note=cost_note,
        )
        return json_success({"group": serialize_group_detail(group, viewer=user)}, status=201)
    except OverlapConflictError as e:
        return json_error(str(e), status=409, code="OVERLAP_CONFLICT")
    except Exception as e:
        return json_error(str(e), status=400)


@csrf_exempt
@require_http_methods(["GET", "PATCH"])
def api_group_detail_update(request: HttpRequest, group_id) -> JsonResponse:
    """GET: Retrieve group details. PATCH: Update group settings (Owner only)."""
    raw_user = get_api_user(request)
    if not raw_user:
        return json_error("Authentication required.", status=401, code="AUTH_REQUIRED")
    user = _get_verified_api_user(request)
    if not user:
        return json_error("Verified student account required.", status=403, code="VERIFICATION_REQUIRED")

    try:
        group = AccommodationGroup.objects.select_related(
            "initiated_by", "current_owner", "stay_location"
        ).prefetch_related("memberships__user").get(id=group_id)
    except (AccommodationGroup.DoesNotExist, ValueError):
        return json_error("Accommodation group not found.", status=404, code="NOT_FOUND")

    if request.method == "GET":
        return json_success({"group": serialize_group_detail(group, viewer=user)})

    # PATCH
    csrf_err = _enforce_csrf_for_cookie_mutation(request)
    if csrf_err:
        return csrf_err
    if group.current_owner != user and not user.is_staff:
        return json_error("Only the group owner can update group settings.", status=403, code="FORBIDDEN")

    body, err = parse_json_body(request)
    if err:
        return err

    def _opt_str(key):
        if key not in body:
            return None
        val = body.get(key)
        return val.strip() if isinstance(val, str) else ("" if val is None else str(val).strip())

    try:
        from accommodate.services.group_service import _UNSET
        cost_kwarg = _UNSET
        if "estimated_cost_amount" in body:
            if body["estimated_cost_amount"] is None or body["estimated_cost_amount"] == "":
                cost_kwarg = None
            else:
                try:
                    cost_kwarg = Decimal(str(body["estimated_cost_amount"]))
                except (InvalidOperation, ValueError, TypeError):
                    return json_error("Invalid estimated_cost_amount.", status=400)

        # Update metadata if supplied
        update_group_details(
            group_id=group.id,
            actor=user,
            title=_opt_str("title") if "title" in body else _UNSET,
            destination_city=_opt_str("destination_city") if "destination_city" in body else _UNSET,
            location_within_city=_opt_str("location_within_city") if "location_within_city" in body else _UNSET,
            lodging_name=_opt_str("lodging_name") if "lodging_name" in body else _UNSET,
            maps_url=_opt_str("maps_url") if "maps_url" in body else _UNSET,
            description=_opt_str("description") if "description" in body else _UNSET,
            estimated_cost_amount=cost_kwarg,
            estimated_cost_basis=_opt_str("estimated_cost_basis") if "estimated_cost_basis" in body else _UNSET,
            cost_note=_opt_str("cost_note") if "cost_note" in body else _UNSET,
        )

        if "member_limit" in body:
            if body["member_limit"] is None:
                limit = None
            else:
                try:
                    limit = int(body["member_limit"])
                except (ValueError, TypeError):
                    return json_error("member_limit must be an integer or null.", status=400)
            update_member_limit(group.id, user, limit)

        if "admission_mode" in body:
            set_admission_mode(group.id, user, str(body["admission_mode"] or ""))

        if "recruitment_status" in body:
            toggle_recruitment(group.id, user, str(body["recruitment_status"] or ""))

        group.refresh_from_db()
        return json_success({"group": serialize_group_detail(group, viewer=user)})
    except AccommodatePermissionDenied as e:
        return json_error(str(e), status=403, code="FORBIDDEN")
    except Exception as e:
        return json_error(str(e), status=400)


@csrf_exempt
@require_POST
def api_group_apply(request: HttpRequest, group_id) -> JsonResponse:
    """Submit join application for an accommodation group."""
    csrf_err = _enforce_csrf_for_cookie_mutation(request)
    if csrf_err:
        return csrf_err
    raw_user = get_api_user(request)
    if not raw_user:
        return json_error("Authentication required.", status=401, code="AUTH_REQUIRED")
    user = _get_verified_api_user(request)
    if not user:
        return json_error("Verified student account required.", status=403, code="VERIFICATION_REQUIRED")

    body, err = parse_json_body(request)
    if err:
        return err

    raw_start = body.get("start_date")
    raw_end = body.get("end_date")
    raw_msg = body.get("message")
    start_str = raw_start.strip() if isinstance(raw_start, str) else ""
    end_str = raw_end.strip() if isinstance(raw_end, str) else ""
    message = raw_msg.strip() if isinstance(raw_msg, str) else ""

    if not start_str or not end_str:
        return json_error("start_date and end_date are required.")

    try:
        start_d = datetime.strptime(start_str, "%Y-%m-%d").date()
        end_d = datetime.strptime(end_str, "%Y-%m-%d").date()
        if end_d <= start_d:
            return json_error("end_date must be after start_date.")
        stay_range = Range(start_d, end_d, bounds="[]")
    except ValueError:
        return json_error("Dates must be in YYYY-MM-DD format.")

    try:
        app = submit_application(group_id, user, stay_range, message=message)
        return json_success({"application": serialize_application(app)}, status=201)
    except OverlapConflictError as e:
        return json_error(str(e), status=409, code="OVERLAP_CONFLICT")
    except (GroupStateError, ApplicationStateError, AccommodatePermissionDenied) as e:
        return json_error(str(e), status=400)


@require_GET
def api_group_inbox(request: HttpRequest, group_id) -> JsonResponse:
    """Owner's view of incoming applications."""
    raw_user = get_api_user(request)
    if not raw_user:
        return json_error("Authentication required.", status=401, code="AUTH_REQUIRED")
    user = _get_verified_api_user(request)
    if not user:
        return json_error("Verified student account required.", status=403, code="VERIFICATION_REQUIRED")

    try:
        inbox = get_group_inbox(group_id, user)
        return json_success({
            "pending_applications": [serialize_application(a) for a in inbox["pending_applications"]],
            "waitlisted_applications": [serialize_application(a) for a in inbox["waitlisted_applications"]],
            "past_applications": [serialize_application(a) for a in inbox["past_applications"]],
        })
    except AccommodationGroup.DoesNotExist:
        return json_error("Accommodation group not found.", status=404, code="NOT_FOUND")
    except PermissionDenied as e:
        return json_error(str(e), status=403, code="FORBIDDEN")


@csrf_exempt
@require_POST
def api_application_approve(request: HttpRequest, application_id) -> JsonResponse:
    """Group owner approves manual application."""
    csrf_err = _enforce_csrf_for_cookie_mutation(request)
    if csrf_err:
        return csrf_err
    user = _get_verified_api_user(request)
    if not user:
        return json_error("Authentication required.", status=401 if not get_api_user(request) else 403, code="AUTH_REQUIRED")

    try:
        membership = approve_manual(application_id, user)
        return json_success({"membership": serialize_membership(membership)})
    except CapacityRequiredError as e:
        return json_error(str(e), status=409, code="CAPACITY_REQUIRED")
    except Exception as e:
        return json_error(str(e), status=400)


@csrf_exempt
@require_POST
def api_application_reject(request: HttpRequest, application_id) -> JsonResponse:
    """Group owner rejects application."""
    csrf_err = _enforce_csrf_for_cookie_mutation(request)
    if csrf_err:
        return csrf_err
    user = _get_verified_api_user(request)
    if not user:
        return json_error("Authentication required.", status=401 if not get_api_user(request) else 403, code="AUTH_REQUIRED")

    body, err = parse_json_body(request)
    if err and request.body:
        return err
    raw_reason = body.get("reason") if isinstance(body, dict) else ""
    reason = raw_reason.strip() if isinstance(raw_reason, str) else ""

    try:
        app = reject_application(application_id, user, reason)
        return json_success({"application": serialize_application(app)})
    except AccommodatePermissionDenied as e:
        return json_error(str(e), status=403, code="FORBIDDEN")
    except Exception as e:
        return json_error(str(e), status=400)


@csrf_exempt
@require_POST
def api_application_withdraw(request: HttpRequest, application_id) -> JsonResponse:
    """Applicant withdraws their application."""
    csrf_err = _enforce_csrf_for_cookie_mutation(request)
    if csrf_err:
        return csrf_err
    user = _get_verified_api_user(request)
    if not user:
        return json_error("Authentication required.", status=401 if not get_api_user(request) else 403, code="AUTH_REQUIRED")

    try:
        app = withdraw_application(application_id, user)
        return json_success({"application": serialize_application(app)})
    except Exception as e:
        return json_error(str(e), status=400)


@csrf_exempt
@require_POST
def api_membership_leave(request: HttpRequest, membership_id) -> JsonResponse:
    """Member voluntarily departs group."""
    csrf_err = _enforce_csrf_for_cookie_mutation(request)
    if csrf_err:
        return csrf_err
    user = _get_verified_api_user(request)
    if not user:
        return json_error("Authentication required.", status=401 if not get_api_user(request) else 403, code="AUTH_REQUIRED")

    try:
        membership = leave_group(membership_id, user)
        return json_success({"membership": serialize_membership(membership)})
    except Exception as e:
        return json_error(str(e), status=400)


@csrf_exempt
@require_POST
def api_membership_dates(request: HttpRequest, membership_id) -> JsonResponse:
    """Member updates declared stay period."""
    csrf_err = _enforce_csrf_for_cookie_mutation(request)
    if csrf_err:
        return csrf_err
    user = _get_verified_api_user(request)
    if not user:
        return json_error("Authentication required.", status=401 if not get_api_user(request) else 403, code="AUTH_REQUIRED")

    body, err = parse_json_body(request)
    if err:
        return err

    raw_start = body.get("start_date")
    raw_end = body.get("end_date")
    start_str = raw_start.strip() if isinstance(raw_start, str) else ""
    end_str = raw_end.strip() if isinstance(raw_end, str) else ""

    if not start_str or not end_str:
        return json_error("start_date and end_date are required.")

    try:
        start_d = datetime.strptime(start_str, "%Y-%m-%d").date()
        end_d = datetime.strptime(end_str, "%Y-%m-%d").date()
        if end_d <= start_d:
            return json_error("end_date must be after start_date.")
        new_stay = Range(start_d, end_d, bounds="[]")
    except ValueError:
        return json_error("Dates must be in YYYY-MM-DD format.")

    try:
        change = update_planned_stay(membership_id, user, new_stay)
        membership = change.membership
        return json_success({"membership": serialize_membership(membership)})
    except OverlapConflictError as e:
        return json_error(str(e), status=409, code="OVERLAP_CONFLICT")
    except Exception as e:
        return json_error(str(e), status=400)


@require_GET
def api_reputation_detail(request: HttpRequest, enrollment: str) -> JsonResponse:
    """Get a student's accommodation reputation snapshot (verified student auth required)."""
    raw_user = get_api_user(request)
    if not raw_user:
        return json_error("Authentication required.", status=401, code="AUTH_REQUIRED")
    caller = _get_verified_api_user(request)
    if not caller:
        return json_error("Verified student account required.", status=403, code="VERIFICATION_REQUIRED")

    norm_enrollment = enrollment.strip().upper()
    target_user = User.objects.filter(enrollment_number=norm_enrollment, is_active=True, is_deleted=False).first()
    if not target_user:
        return json_error("Reputation record not found.", status=404, code="NOT_FOUND")
    snapshot = AccommodationReputationSnapshot.objects.filter(user=target_user).first()
    return json_success({
        "enrollment_number": norm_enrollment,
        "reputation": serialize_reputation_snapshot(snapshot),
    })
