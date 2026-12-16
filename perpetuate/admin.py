"""Django admin configuration for PERPETUATE curriculum, contributions, files, and moderation."""

from django.contrib import admin
from django.utils import timezone

from .models import (
    CourseOffering,
    ResourceAttachment,
    ResourceContribution,
    ResourceLike,
    ResourceReport,
    StoredFile,
    StudyList,
    StudyListItem,
    Subject,
    SubjectAlias,
)


class CourseOfferingInline(admin.TabularInline):
    model = CourseOffering
    extra = 1
    fields = ('branch', 'semester', 'study_year', 'offering_role')
    readonly_fields = ('study_year',)


class SubjectAliasInline(admin.TabularInline):
    model = SubjectAlias
    extra = 1
    fields = ('alias', 'alias_normalized', 'status', 'proposed_by', 'reviewed_by', 'reviewed_at')
    readonly_fields = ('alias_normalized', 'reviewed_by', 'reviewed_at')


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = (
        'code',
        'title',
        'offering_department',
        'course_kind',
        'is_elective',
        'credits',
        'is_active',
    )
    list_filter = ('course_kind', 'is_elective', 'offering_department', 'is_active')
    search_fields = ('code', 'title', 'title_normalized', 'slug', 'aliases__alias')
    readonly_fields = ('title_normalized', 'created_at')
    inlines = [CourseOfferingInline, SubjectAliasInline]


@admin.register(CourseOffering)
class CourseOfferingAdmin(admin.ModelAdmin):
    list_display = ('subject', 'branch', 'study_year', 'semester', 'offering_role')
    list_filter = ('branch', 'study_year', 'semester', 'offering_role')
    search_fields = ('subject__code', 'subject__title', 'branch')
    autocomplete_fields = ('subject',)


@admin.register(SubjectAlias)
class SubjectAliasAdmin(admin.ModelAdmin):
    list_display = ('alias', 'alias_normalized', 'subject', 'status', 'proposed_by', 'reviewed_by', 'reviewed_at')
    list_filter = ('status', 'subject__offering_department')
    search_fields = ('alias', 'alias_normalized', 'subject__code', 'subject__title')
    readonly_fields = ('alias_normalized', 'reviewed_by', 'reviewed_at', 'created_at')
    autocomplete_fields = ('subject',)
    actions = ['approve_aliases', 'reject_aliases']

    @admin.action(description='Approve selected aliases')
    def approve_aliases(self, request, queryset):
        queryset.update(status='APPROVED', reviewed_by=request.user, reviewed_at=timezone.now())

    @admin.action(description='Reject selected aliases')
    def reject_aliases(self, request, queryset):
        queryset.update(status='REJECTED', reviewed_by=request.user, reviewed_at=timezone.now())


class ResourceAttachmentInline(admin.TabularInline):
    model = ResourceAttachment
    extra = 0
    fields = ('display_order', 'standardized_filename', 'original_filename', 'stored_file')
    readonly_fields = ('stored_file', 'created_at')


@admin.register(StoredFile)
class StoredFileAdmin(admin.ModelAdmin):
    list_display = ('sha256', 'extension', 'byte_size', 'dedupe_hits', 'created_at')
    list_filter = ('extension',)
    search_fields = ('sha256',)
    readonly_fields = ('sha256', 'byte_size', 'extension', 'mime_type', 'dedupe_hits', 'created_at')


@admin.register(ResourceContribution)
class ResourceContributionAdmin(admin.ModelAdmin):
    list_display = (
        'title',
        'subject',
        'contribution_type',
        'exam_type',
        'branch',
        'semester',
        'is_elective',
        'is_miscellaneous',
        'is_anonymous',
        'is_public_sample',
        'likes_count',
        'status',
    )
    list_filter = (
        'status',
        'contribution_type',
        'exam_type',
        'branch',
        'is_elective',
        'is_miscellaneous',
        'is_anonymous',
    )
    list_editable = ('is_public_sample',)
    search_fields = ('title', 'subject__code', 'subject__title', 'contributor__enrollment_number')
    readonly_fields = ('likes_count', 'downloads_count', 'created_at', 'updated_at')
    autocomplete_fields = ('subject',)
    inlines = [ResourceAttachmentInline]
    actions = ['mark_active', 'takedown_resources']

    @admin.action(description='Restore / Mark Active')
    def mark_active(self, request, queryset):
        queryset.update(status='ACTIVE', moderated_by=request.user, moderated_at=timezone.now())

    @admin.action(description='Take Down Illicit / Removed Resources')
    def takedown_resources(self, request, queryset):
        queryset.update(status='REMOVED', moderated_by=request.user, moderated_at=timezone.now())


@admin.register(ResourceReport)
class ResourceReportAdmin(admin.ModelAdmin):
    list_display = ('resource', 'reason', 'reporter', 'status', 'resolved_by', 'created_at')
    list_filter = ('status', 'reason')
    search_fields = ('resource__title', 'reporter__enrollment_number', 'details')
    readonly_fields = ('created_at',)


admin.site.register(ResourceLike)
admin.site.register(StudyList)
admin.site.register(StudyListItem)
