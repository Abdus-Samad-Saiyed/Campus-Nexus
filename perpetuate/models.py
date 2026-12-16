"""
Schema for PERPETUATE canonical courses, per-branch semester offerings,
and non-overlapping student-proposed subject aliases.
"""

import re
import uuid
from django.conf import settings
from django.db import models
from django.utils.text import slugify


BRANCH_CHOICES = [
    ('CSE', 'Computer Science & Engineering'),
    ('ITE', 'Information Technology'),
    ('ECE', 'Electronics & Communication Engineering'),
    ('MEC', 'Mechanical Engineering'),
    ('ELE', 'Electrical Engineering'),
    ('CIV', 'Civil Engineering'),
    ('MME', 'Metallurgical & Materials Engineering'),
    ('CHE', 'Chemical Engineering'),
    ('ALL', 'All / Common'),
]

DEPARTMENT_CHOICES = BRANCH_CHOICES + [
    ('MAT', 'Mathematics'),
    ('PHY', 'Physics'),
    ('CHM', 'Chemistry'),
    ('HST', 'Humanities & Social Sciences'),
    ('NBA', 'NBA Institutional Cell'),
    ('WSH', 'Workshop'),
    ('GEN', 'Institute / General'),
]

COURSE_KIND_CHOICES = [
    ('CORE', 'Core / Lab / Project'),
    ('ELECTIVE', 'Department / Program Elective'),
    ('OPEN_ELECTIVE', 'Institute Open Elective'),
    ('HONORS', 'Honors Elective'),
    ('AUDIT', 'Compulsory Audit Course'),
    ('MISC', 'Miscellaneous / Unassigned'),
]

OFFERING_ROLE_CHOICES = [
    ('CORE', 'Core Theory'),
    ('LAB', 'Laboratory'),
    ('PROJECT_SEMINAR', 'Project / Seminar / Training'),
    ('ELECTIVE', 'Program Elective'),
    ('OPEN_ELECTIVE', 'Institute Open Elective'),
    ('HONORS', 'Honors Elective'),
    ('AUDIT', 'Compulsory Audit'),
]


def normalize_course_code(code: str) -> str:
    """Normalize codes like 'CST-306' or 'mmt: 201' to canonical uppercase 'CST306'."""
    return re.sub(r'[^A-Z0-9]', '', str(code or '').upper())


def normalize_title_key(title: str) -> str:
    """Normalize a subject title for case/whitespace/punctuation-insensitive matching."""
    cleaned = re.sub(r'\s+', ' ', str(title or '').strip().lower())
    return cleaned


def normalize_alias_key(alias: str) -> str:
    """Normalize aliases like 'D.A.A.' / 'daa' -> 'DAA' to prevent overlaps."""
    return re.sub(r'[^A-Z0-9]', '', str(alias or '').upper())


class Subject(models.Model):
    """Canonical academic subject or elective."""

    code = models.CharField(max_length=24, db_index=True)
    title = models.CharField(max_length=200)
    title_normalized = models.CharField(max_length=200, db_index=True)
    slug = models.SlugField(max_length=230, unique=True)
    offering_department = models.CharField(max_length=16, choices=DEPARTMENT_CHOICES, default='GEN')
    course_kind = models.CharField(max_length=20, choices=COURSE_KIND_CHOICES, default='CORE')
    is_elective = models.BooleanField(default=False, db_index=True)
    credits = models.PositiveSmallIntegerField(default=3)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_perpetuate_subjects',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['code', 'title']
        constraints = [
            models.UniqueConstraint(
                fields=['code', 'title_normalized'],
                name='uniq_perpetuate_subject_code_title',
            ),
        ]
        indexes = [
            models.Index(fields=['is_elective', 'course_kind'], name='idx_subj_elective_kind'),
            models.Index(fields=['offering_department', 'code'], name='idx_subj_dept_code'),
        ]

    def save(self, *args, **kwargs):
        self.code = normalize_course_code(self.code) or 'MISC'
        self.title = re.sub(r'\s+', ' ', str(self.title or '').strip())
        self.title_normalized = normalize_title_key(self.title)
        if not self.slug:
            using_db = kwargs.get('using') or self._state.db or 'default'
            base_slug = slugify(f"{self.code}-{self.title}")[:210] or slugify(self.code) or 'subject'
            candidate = base_slug
            suffix = 2
            while Subject.objects.using(using_db).filter(slug=candidate).exclude(pk=self.pk).exists():
                candidate = f"{base_slug[:200]}-{suffix}"
                suffix += 1
            self.slug = candidate
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.code} — {self.title}"


class CourseOffering(models.Model):
    """Maps a canonical Subject to each (branch, semester) where it is taught."""

    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name='offerings')
    branch = models.CharField(max_length=8, choices=BRANCH_CHOICES, db_index=True)
    semester = models.PositiveSmallIntegerField(null=True, blank=True, db_index=True)
    study_year = models.PositiveSmallIntegerField(null=True, blank=True, db_index=True)
    offering_role = models.CharField(max_length=20, choices=OFFERING_ROLE_CHOICES, default='CORE')

    class Meta:
        ordering = ['branch', 'semester', 'subject__code']
        constraints = [
            models.UniqueConstraint(
                fields=['subject', 'branch', 'semester'],
                condition=models.Q(semester__isnull=False),
                name='uniq_offering_subject_branch_sem',
            ),
            models.UniqueConstraint(
                fields=['subject', 'branch'],
                condition=models.Q(semester__isnull=True),
                name='uniq_offering_subject_branch_elective',
            ),
        ]
        indexes = [
            models.Index(fields=['branch', 'semester'], name='idx_offering_branch_sem'),
            models.Index(fields=['branch', 'study_year'], name='idx_offering_branch_year'),
        ]

    def save(self, *args, **kwargs):
        if self.semester is not None and 1 <= int(self.semester) <= 8:
            self.study_year = (int(self.semester) + 1) // 2
        else:
            self.study_year = None
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        sem_lbl = f"Sem {self.semester}" if self.semester else "Elective"
        return f"{self.branch} {sem_lbl}: {self.subject.code} ({self.subject.title})"


class SubjectAlias(models.Model):
    """Student-proposed or curated short/colloquial alias mapped to a unique Subject."""

    STATUS_CHOICES = [
        ('PENDING', 'Pending Admin Approval'),
        ('APPROVED', 'Approved'),
        ('REJECTED', 'Rejected'),
    ]

    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name='aliases')
    alias = models.CharField(max_length=100)
    alias_normalized = models.CharField(max_length=100, unique=True, db_index=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default='APPROVED', db_index=True)
    proposed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='proposed_subject_aliases',
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_subject_aliases',
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['alias']

    def save(self, *args, **kwargs):
        self.alias = re.sub(r'\s+', ' ', str(self.alias or '').strip())
        self.alias_normalized = normalize_alias_key(self.alias)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.alias} -> {self.subject.code} [{self.status}]"


CONTRIBUTION_TYPE_CHOICES = [
    ('PYQ', 'Previous Year Question (PYQ)'),
    ('NOTES', 'Notes'),
    ('REFERENCE', 'Reference Material'),
    ('PRACTICE', 'Practice Problems'),
    ('SOLUTIONS', 'Worked Solutions'),
    ('LAB', 'Lab Manual or Exercises'),
    ('ASSIGNMENT', 'Assignment'),
    ('PROJECT', 'Project Material'),
    ('EXTRA', 'Other Material'),
]

EXAM_TYPE_CHOICES = [
    ('MIDSEM', 'MidSem'),
    ('ENDSEM', 'EndSem'),
    ('QUIZ', 'Quiz'),
    ('SUPPLEMENTARY', 'Supplementary Exam'),
    ('PRACTICAL', 'Practical Exam'),
    ('VIVA', 'Viva'),
    ('OTHER', 'Other / N/A'),
]

RESOURCE_STATUS_CHOICES = [
    ('ACTIVE', 'Active'),
    ('FLAGGED', 'Flagged / Under Review'),
    ('REMOVED', 'Removed by Admin'),
]


class StoredFile(models.Model):
    """Content-addressed storage blob deduplicated by SHA-256 digest."""

    sha256 = models.CharField(max_length=64, unique=True, db_index=True)
    file = models.FileField(upload_to='perpetuate_files/%Y/%m/')
    byte_size = models.BigIntegerField(default=0)
    extension = models.CharField(max_length=16, blank=True)
    mime_type = models.CharField(max_length=120, blank=True)
    dedupe_hits = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    @property
    def human_size(self) -> str:
        size = float(self.byte_size or 0)
        for unit in ('B', 'KB', 'MB', 'GB'):
            if size < 1024 or unit == 'GB':
                return f"{int(size)} {unit}" if unit == 'B' else f"{size:.1f} {unit}"
            size /= 1024.0
        return f"{self.byte_size} B"

    def __str__(self) -> str:
        return f"{self.sha256[:12]}... ({self.extension}, {self.human_size})"


def extract_joining_year_from_user(user) -> int | None:
    """Resolve senior batch/enrollment joining year from user metadata or enrollment number."""
    if not user:
        return None
    jy = getattr(user, 'joining_year', None)
    if jy and 2000 <= int(jy) <= 2100:
        return int(jy)
    enr = str(getattr(user, 'enrollment_number', '') or '').strip().upper()
    m = re.match(r'^(\d{4})[BMP]', enr)
    if m:
        return int(m.group(1))
    return None


class ResourceContribution(models.Model):
    """Student-contributed academic resource footprint (PYQ, Notes, Reference, or Extra)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=180)
    description = models.TextField(max_length=1500, blank=True)
    contribution_type = models.CharField(max_length=16, choices=CONTRIBUTION_TYPE_CHOICES, default='PYQ', db_index=True)
    exam_type = models.CharField(max_length=16, choices=EXAM_TYPE_CHOICES, default='OTHER', db_index=True)
    academic_year_label = models.CharField(max_length=20, blank=True, help_text='Optional exam/session year, e.g. 2025')

    subject = models.ForeignKey(Subject, on_delete=models.PROTECT, related_name='resources')
    branch = models.CharField(max_length=8, choices=BRANCH_CHOICES, default='ALL', db_index=True)
    semester = models.PositiveSmallIntegerField(null=True, blank=True, db_index=True)
    study_year = models.PositiveSmallIntegerField(null=True, blank=True, db_index=True)
    is_elective = models.BooleanField(default=False, db_index=True)
    is_miscellaneous = models.BooleanField(default=False, db_index=True)

    contributor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='perpetuate_contributions',
    )
    contributor_joining_year = models.PositiveSmallIntegerField(null=True, blank=True, db_index=True)
    is_anonymous = models.BooleanField(default=False, db_index=True)

    external_gdrive_url = models.URLField(max_length=500, blank=True)
    is_public_sample = models.BooleanField(default=False, db_index=True)
    likes_count = models.PositiveIntegerField(default=0, db_index=True)
    downloads_count = models.PositiveIntegerField(default=0)

    status = models.CharField(max_length=16, choices=RESOURCE_STATUS_CHOICES, default='ACTIVE', db_index=True)
    moderation_note = models.CharField(max_length=300, blank=True)
    moderated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='moderated_perpetuate_resources',
    )
    moderated_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-likes_count', '-created_at']
        indexes = [
            models.Index(fields=['status', '-likes_count', '-created_at'], name='idx_perp_active_likes'),
            models.Index(fields=['status', 'branch', 'semester'], name='idx_perp_branch_sem'),
            models.Index(fields=['status', 'is_elective', 'is_miscellaneous'], name='idx_perp_elective_misc'),
            models.Index(fields=['status', 'contributor_joining_year'], name='idx_perp_batch_year'),
        ]

    def save(self, *args, **kwargs):
        self.title = re.sub(r'\s+', ' ', str(self.title or '').strip())
        if self.subject_id:
            if self.subject.course_kind == 'MISC':
                self.is_miscellaneous = True
                self.is_elective = False
            elif self.subject.is_elective:
                self.is_elective = True
                self.is_miscellaneous = False
        if self.is_elective or self.is_miscellaneous:
            self.semester = None
            self.study_year = None
        elif self.semester is not None and 1 <= int(self.semester) <= 8:
            self.study_year = (int(self.semester) + 1) // 2
        else:
            self.study_year = None
        if self.contributor and not self.contributor_joining_year:
            self.contributor_joining_year = extract_joining_year_from_user(self.contributor)
        super().save(*args, **kwargs)

    @property
    def is_visible_publicly(self) -> bool:
        return self.status in ('ACTIVE', 'FLAGGED')

    @property
    def public_contributor_label(self) -> str:
        batch_suffix = f"Batch {self.contributor_joining_year}" if self.contributor_joining_year else "Senior Batch"
        if self.is_anonymous or not self.contributor:
            return f"Anonymous Trailblazer · {batch_suffix}"
        full_name = f"{self.contributor.first_name} {self.contributor.last_name}".strip()
        display = full_name or self.contributor.enrollment_number
        return f"{display} ({self.contributor.enrollment_number})"

    @property
    def scope_badge_label(self) -> str:
        if self.is_miscellaneous:
            return "Miscellaneous (Needs Categorization)"
        if self.is_elective:
            return "Elective" if self.branch == 'ALL' else f"{self.branch} Elective"
        if self.semester:
            branch_lbl = "All Branches" if self.branch == 'ALL' else self.branch
            return f"Sem {self.semester} · {branch_lbl}"
        return self.branch

    def __str__(self) -> str:
        return f"{self.title} [{self.subject.code}]"


class ResourceAttachment(models.Model):
    """Individual standardized file attached to a ResourceContribution."""

    resource = models.ForeignKey(ResourceContribution, on_delete=models.CASCADE, related_name='attachments')
    stored_file = models.ForeignKey(StoredFile, on_delete=models.PROTECT, related_name='attachments')
    display_order = models.PositiveSmallIntegerField(default=1)
    original_filename = models.CharField(max_length=255)
    standardized_filename = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['display_order', 'id']

    @property
    def is_image(self) -> bool:
        return self.stored_file.extension in ('png', 'jpg', 'jpeg', 'webp')

    @property
    def is_pdf(self) -> bool:
        return self.stored_file.extension == 'pdf'

    @property
    def is_text(self) -> bool:
        return self.stored_file.extension == 'txt'

    def __str__(self) -> str:
        return f"{self.standardized_filename} ({self.stored_file.human_size})"


class ResourceLike(models.Model):
    """Upvotes driving default Most-Liked ranking in PERPETUATE."""

    resource = models.ForeignKey(ResourceContribution, on_delete=models.CASCADE, related_name='likes')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='perpetuate_likes')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['resource', 'user'], name='uniq_perpetuate_resource_like'),
        ]


class StudyList(models.Model):
    """Student-curated collections including built-in Starred, Read Later, and custom lists."""

    SYSTEM_KIND_CHOICES = [
        ('STARRED', 'Starred'),
        ('READ_LATER', 'Read Later'),
        ('CUSTOM', 'Custom List'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='perpetuate_lists')
    name = models.CharField(max_length=80)
    slug = models.SlugField(max_length=96)
    system_kind = models.CharField(max_length=16, choices=SYSTEM_KIND_CHOICES, default='CUSTOM', db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['system_kind', 'name']
        constraints = [
            models.UniqueConstraint(fields=['owner', 'slug'], name='uniq_perpetuate_list_owner_slug'),
        ]

    def save(self, *args, **kwargs):
        self.name = re.sub(r'\s+', ' ', str(self.name or '').strip())
        if not self.slug:
            self.slug = slugify(self.name)[:90] or 'study-list'
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.owner.enrollment_number}: {self.name}"


class StudyListItem(models.Model):
    """Membership linking a ResourceContribution into a student's StudyList."""

    study_list = models.ForeignKey(StudyList, on_delete=models.CASCADE, related_name='items')
    resource = models.ForeignKey(ResourceContribution, on_delete=models.CASCADE, related_name='list_entries')
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-added_at']
        constraints = [
            models.UniqueConstraint(fields=['study_list', 'resource'], name='uniq_perpetuate_studylist_item'),
        ]


class ResourceReport(models.Model):
    """Student report against illicit, spam, miscategorized, or broken PERPETUATE submissions."""

    REASON_CHOICES = [
        ('INAPPROPRIATE', 'Illicit / Inappropriate Content'),
        ('SPAM', 'Spam / Irrelevant Material'),
        ('COPYRIGHT', 'Confidential Exam Leak / Copyright'),
        ('WRONG_TAG', 'Wrong Subject / Semester Tag'),
        ('BROKEN', 'Corrupted File / Dead Drive Link'),
    ]

    STATUS_CHOICES = [
        ('OPEN', 'Open'),
        ('RESOLVED', 'Dismissed / Kept Active'),
        ('TAKEDOWN', 'Confirmed Takedown'),
    ]

    resource = models.ForeignKey(ResourceContribution, on_delete=models.CASCADE, related_name='reports')
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='perpetuate_reports')
    reason = models.CharField(max_length=24, choices=REASON_CHOICES)
    details = models.TextField(max_length=600, blank=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default='OPEN', db_index=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='resolved_perpetuate_reports',
    )
    resolution_note = models.CharField(max_length=300, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['resource', 'reporter'], name='uniq_perpetuate_report_per_user'),
        ]

    def __str__(self) -> str:
        return f"Report({self.reason}) on {self.resource_id} [{self.status}]"
