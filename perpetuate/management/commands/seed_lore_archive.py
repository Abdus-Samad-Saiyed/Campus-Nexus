"""
Idempotent command to ingest the bundled NIT Srinagar LORE archive (34 PNG PYQs)
into PERPETUATE using canonical Subjects, standardized filenames, and SHA-256 deduplication.
"""

from pathlib import Path

from django.conf import settings
from django.core.files.base import File
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q

from accounts.models import User
from perpetuate.management.commands.seed_curriculum import seed_curriculum_data
from perpetuate.models import ResourceContribution, Subject
from perpetuate.services.upload_service import attach_validated_files_to_resource, validate_perpetuate_file


LORE_AUTHOR_ENROLLMENT = '2024BCSE065'
LORE_AUTHOR_FIRST_NAME = 'Abdus'
LORE_AUTHOR_LAST_NAME = 'Samad Saiyed'
LORE_AUTHOR_EMAIL = 'asaiyed_2024BCSE065@nitsri.ac.in'
LORE_AUTHOR_JOINING_YEAR = 2024


LORE_MANIFEST = [
    {
        'title': '4th Sem CSE MidSem — Data Structures',
        'code': 'CST250',
        'subject_title': 'Data Structures',
        'branch': 'CSE',
        'semester': 4,
        'contribution_type': 'PYQ',
        'exam_type': 'MIDSEM',
        'academic_year_label': '2025',
        'likes_seed': 48,
        'joining_year': 2024,
        'is_anonymous': False,
        'files': ['4th-Sem-CSE/MidSem/Data Structures.png'],
    },
    {
        'title': '4th Sem CSE MidSem — Digital Electronics & Logic Design',
        'code': 'ECT251',
        'subject_title': 'Digital Electronics & Logic Design',
        'branch': 'CSE',
        'semester': 4,
        'contribution_type': 'PYQ',
        'exam_type': 'MIDSEM',
        'academic_year_label': '2025',
        'likes_seed': 39,
        'joining_year': 2024,
        'is_anonymous': False,
        'files': ['4th-Sem-CSE/MidSem/Digital Electronics and Logic Design.png'],
    },
    {
        'title': '4th Sem CSE MidSem — Internet & Web Technologies',
        'code': 'CST252',
        'subject_title': 'Internet & Web Technologies',
        'branch': 'CSE',
        'semester': 4,
        'contribution_type': 'PYQ',
        'exam_type': 'MIDSEM',
        'academic_year_label': '2025',
        'likes_seed': 34,
        'joining_year': 2024,
        'is_anonymous': False,
        'files': ['4th-Sem-CSE/MidSem/Internet and Web Technologies.png'],
    },
    {
        'title': '4th Sem CSE MidSem — Probability & Statistics',
        'code': 'MAT217',
        'subject_title': 'Probability & Statistics',
        'branch': 'CSE',
        'semester': 4,
        'contribution_type': 'PYQ',
        'exam_type': 'MIDSEM',
        'academic_year_label': '2025',
        'likes_seed': 44,
        'joining_year': 2024,
        'is_anonymous': False,
        'files': ['4th-Sem-CSE/MidSem/Probability & Statistics.png'],
    },
    {
        'title': '4th Sem CSE MidSem — Project Management',
        'code': 'HST058',
        'subject_title': 'Project Management',
        'branch': 'CSE',
        'semester': 4,
        'contribution_type': 'PYQ',
        'exam_type': 'MIDSEM',
        'academic_year_label': '2025',
        'likes_seed': 27,
        'joining_year': 2024,
        'is_anonymous': False,
        'files': ['4th-Sem-CSE/MidSem/Project Management.png'],
    },
    {
        'title': '4th Sem CSE MidSem — Theory of Computation',
        'code': 'CST253',
        'subject_title': 'Theory of Computation',
        'branch': 'CSE',
        'semester': 4,
        'contribution_type': 'PYQ',
        'exam_type': 'MIDSEM',
        'academic_year_label': '2025',
        'likes_seed': 51,
        'joining_year': 2024,
        'is_anonymous': False,
        'files': ['4th-Sem-CSE/MidSem/TOC-1.png', '4th-Sem-CSE/MidSem/TOC-2.png'],
    },
    {
        'title': '5th Sem CSE MidSem — Communication Systems',
        'code': 'ECT307',
        'subject_title': 'Communication Systems',
        'branch': 'CSE',
        'semester': 5,
        'contribution_type': 'PYQ',
        'exam_type': 'MIDSEM',
        'academic_year_label': '2025',
        'likes_seed': 29,
        'joining_year': 2024,
        'is_anonymous': False,
        'files': ['5th-Sem-CSE/Midsem/Communication Systems.png'],
    },
    {
        'title': '5th Sem CSE MidSem — Design & Analysis of Algorithms',
        'code': 'CST306',
        'subject_title': 'Design & Analysis of Algorithms',
        'branch': 'CSE',
        'semester': 5,
        'contribution_type': 'PYQ',
        'exam_type': 'MIDSEM',
        'academic_year_label': '2025',
        'likes_seed': 63,
        'joining_year': 2024,
        'is_anonymous': False,
        'files': [
            '5th-Sem-CSE/Midsem/Design and Analysis of Algorithms-1.png',
            '5th-Sem-CSE/Midsem/Design and Analysis of Algorithms-2.png',
        ],
    },
    {
        'title': '5th Sem CSE MidSem — Microprocessor',
        'code': 'CST307',
        'subject_title': 'Microprocessor',
        'branch': 'CSE',
        'semester': 5,
        'contribution_type': 'PYQ',
        'exam_type': 'MIDSEM',
        'academic_year_label': '2025',
        'likes_seed': 31,
        'joining_year': 2024,
        'is_anonymous': False,
        'files': ['5th-Sem-CSE/Midsem/Microprocessors.png'],
    },
    {
        'title': '5th Sem CSE MidSem — Operating Systems',
        'code': 'CST309',
        'subject_title': 'Operating Systems',
        'branch': 'CSE',
        'semester': 5,
        'contribution_type': 'PYQ',
        'exam_type': 'MIDSEM',
        'academic_year_label': '2025',
        'likes_seed': 57,
        'joining_year': 2024,
        'is_anonymous': False,
        'files': [
            '5th-Sem-CSE/Midsem/Operating Systems-1.png',
            '5th-Sem-CSE/Midsem/Operating Systems-2.png',
        ],
    },
    {
        'title': '5th Sem CSE MidSem — Python Programming',
        'code': 'CST310',
        'subject_title': 'Python Programming',
        'branch': 'CSE',
        'semester': 5,
        'contribution_type': 'PYQ',
        'exam_type': 'MIDSEM',
        'academic_year_label': '2025',
        'likes_seed': 36,
        'joining_year': 2024,
        'is_anonymous': False,
        'files': [
            '5th-Sem-CSE/Midsem/Python Programming-1.png',
            '5th-Sem-CSE/Midsem/Python Programming-2.png',
        ],
    },
    {
        'title': '5th Sem CSE EndSem — Communication Systems',
        'code': 'ECT307',
        'subject_title': 'Communication Systems',
        'branch': 'CSE',
        'semester': 5,
        'contribution_type': 'PYQ',
        'exam_type': 'ENDSEM',
        'academic_year_label': '2025',
        'likes_seed': 41,
        'joining_year': 2024,
        'is_anonymous': False,
        'files': [
            '5th-Sem-CSE/Endsem/Communication Systems-1.png',
            '5th-Sem-CSE/Endsem/Communication Systems-2.png',
        ],
    },
    {
        'title': '5th Sem CSE EndSem — Design & Analysis of Algorithms',
        'code': 'CST306',
        'subject_title': 'Design & Analysis of Algorithms',
        'branch': 'CSE',
        'semester': 5,
        'contribution_type': 'PYQ',
        'exam_type': 'ENDSEM',
        'academic_year_label': '2025',
        'likes_seed': 72,
        'joining_year': 2024,
        'is_anonymous': False,
        'files': [
            '5th-Sem-CSE/Endsem/Design and Analysis of Algorithms-1.png',
            '5th-Sem-CSE/Endsem/Design and Analysis of Algorithms-2.png',
        ],
    },
    {
        'title': '5th Sem CSE EndSem — Microprocessor',
        'code': 'CST307',
        'subject_title': 'Microprocessor',
        'branch': 'CSE',
        'semester': 5,
        'contribution_type': 'PYQ',
        'exam_type': 'ENDSEM',
        'academic_year_label': '2025',
        'likes_seed': 40,
        'joining_year': 2024,
        'is_anonymous': False,
        'files': [
            '5th-Sem-CSE/Endsem/Microprocessors-1.png',
            '5th-Sem-CSE/Endsem/Microprocessors-2.png',
        ],
    },
    {
        'title': '5th Sem CSE EndSem — Operating Systems',
        'code': 'CST309',
        'subject_title': 'Operating Systems',
        'branch': 'CSE',
        'semester': 5,
        'contribution_type': 'PYQ',
        'exam_type': 'ENDSEM',
        'academic_year_label': '2025',
        'likes_seed': 68,
        'joining_year': 2024,
        'is_anonymous': False,
        'files': [
            '5th-Sem-CSE/Endsem/Operating Systems-1.png',
            '5th-Sem-CSE/Endsem/Operating Systems-2.png',
            '5th-Sem-CSE/Endsem/Operating Systems-3.png',
        ],
    },
    {
        'title': '5th Sem CSE EndSem — Python Programming',
        'code': 'CST310',
        'subject_title': 'Python Programming',
        'branch': 'CSE',
        'semester': 5,
        'contribution_type': 'PYQ',
        'exam_type': 'ENDSEM',
        'academic_year_label': '2025',
        'likes_seed': 45,
        'joining_year': 2024,
        'is_anonymous': False,
        'files': [
            '5th-Sem-CSE/Endsem/Python Programming-1.png',
            '5th-Sem-CSE/Endsem/Python Programming-2.png',
        ],
    },
    {
        'title': 'Elective MidSem — Applied Statistics',
        'code': 'MATEL01',
        'subject_title': 'Applied Statistics',
        'branch': 'ALL',
        'semester': None,
        'is_elective': True,
        'contribution_type': 'PYQ',
        'exam_type': 'MIDSEM',
        'academic_year_label': '2025',
        'likes_seed': 33,
        'joining_year': 2024,
        'is_anonymous': False,
        'files': ['Electives/Midsem/Applied Statistics.png'],
    },
    {
        'title': 'Elective EndSem — Applied Statistics',
        'code': 'MATEL01',
        'subject_title': 'Applied Statistics',
        'branch': 'ALL',
        'semester': None,
        'is_elective': True,
        'contribution_type': 'PYQ',
        'exam_type': 'ENDSEM',
        'academic_year_label': '2025',
        'likes_seed': 49,
        'joining_year': 2024,
        'is_anonymous': False,
        'files': ['Electives/Endsem/Applied Statistics.png'],
    },
    {
        'title': '5th Sem CSE Quizzes — Design & Analysis of Algorithms (Set of 4)',
        'code': 'CST306',
        'subject_title': 'Design & Analysis of Algorithms',
        'branch': 'CSE',
        'semester': 5,
        'contribution_type': 'PYQ',
        'exam_type': 'QUIZ',
        'academic_year_label': '2025',
        'likes_seed': 54,
        'joining_year': 2024,
        'is_anonymous': False,
        'files': [
            'Quizzes/Design and Analysis of Algorithms-1.png',
            'Quizzes/Design and Analysis of Algorithms-2.png',
            'Quizzes/Design and Analysis of Algorithms-3.png',
            'Quizzes/Design and Analysis of Algorithms-4.png',
        ],
    },
    {
        'title': '5th Sem CSE Quizzes — Operating Systems (Set of 2)',
        'code': 'CST309',
        'subject_title': 'Operating Systems',
        'branch': 'CSE',
        'semester': 5,
        'contribution_type': 'PYQ',
        'exam_type': 'QUIZ',
        'academic_year_label': '2025',
        'likes_seed': 46,
        'joining_year': 2024,
        'is_anonymous': False,
        'files': [
            'Quizzes/Operating Systems-1.png',
            'Quizzes/Operating Systems-2.png',
        ],
    },
]


def _resolve_lore_author(using: str = 'default') -> User:
    """Resolve (or create for fresh/demo DBs) the sole LORE contributor: Abdus Samad Saiyed (2024BCSE065)."""
    author = (
        User.objects.using(using)
        .filter(Q(enrollment_number=LORE_AUTHOR_ENROLLMENT) | Q(username=LORE_AUTHOR_ENROLLMENT))
        .first()
    )
    if author is not None:
        return author

    author = User(
        username=LORE_AUTHOR_ENROLLMENT,
        enrollment_number=LORE_AUTHOR_ENROLLMENT,
        first_name=LORE_AUTHOR_FIRST_NAME,
        last_name=LORE_AUTHOR_LAST_NAME,
        email=LORE_AUTHOR_EMAIL,
        phone_number='9000000065',
        gender='M',
        verified=True,
        is_active=True,
    )
    author.set_unusable_password()
    author.save(using=using)
    return author


def seed_lore_data(using: str = 'default', lore_dir: Path | None = None) -> dict[str, int]:
    """Import all bundled LORE files idempotently into ResourceContribution & ResourceAttachment."""
    base_lore = lore_dir or (Path(settings.BASE_DIR) / 'LORE')
    if not Subject.objects.using(using).exists():
        seed_curriculum_data(using=using)

    author = _resolve_lore_author(using=using)

    stats = {
        'resources_created': 0,
        'attachments_created': 0,
        'deduped': 0,
        'skipped_existing': 0,
        'reattributed': 0,
    }

    with transaction.atomic(using=using):
        for item in LORE_MANIFEST:
            existing = ResourceContribution.objects.using(using).filter(title=item['title']).first()
            if existing is not None:
                if (
                    existing.contributor_id != author.id
                    or existing.contributor_joining_year != LORE_AUTHOR_JOINING_YEAR
                    or existing.is_anonymous
                ):
                    existing.contributor = author
                    existing.contributor_joining_year = LORE_AUTHOR_JOINING_YEAR
                    existing.is_anonymous = False
                    existing.save(using=using, update_fields=['contributor', 'contributor_joining_year', 'is_anonymous'])
                    stats['reattributed'] += 1
                stats['skipped_existing'] += 1
                continue

            subject = Subject.objects.using(using).filter(
                code=item['code'],
                title=item['subject_title'],
            ).first()
            if subject is None:
                subject = Subject.objects.using(using).filter(code=item['code']).first()
            if subject is None:
                continue

            opened_handles = []
            validated_files = []
            try:
                for rel_path in item['files']:
                    full_path = base_lore / rel_path
                    if not full_path.is_file():
                        continue
                    raw_fh = open(full_path, 'rb')
                    opened_handles.append(raw_fh)
                    fh = File(raw_fh, name=full_path.name)
                    ok, _err, ext = validate_perpetuate_file(fh)
                    if ok:
                        validated_files.append((fh, ext))

                if not validated_files:
                    continue

                scope_txt = 'Elective' if item.get('is_elective') else f"Sem {item['semester']}"
                resource = ResourceContribution(
                    title=item['title'],
                    description=(
                        f"Official past assessment archive from NIT Srinagar ({item['branch']} {scope_txt})."
                    ),
                    contribution_type=item['contribution_type'],
                    exam_type=item['exam_type'],
                    academic_year_label=item['academic_year_label'],
                    subject=subject,
                    branch=item['branch'],
                    semester=item['semester'],
                    is_elective=bool(item.get('is_elective', False)),
                    contributor=author,
                    contributor_joining_year=LORE_AUTHOR_JOINING_YEAR,
                    is_anonymous=False,
                    likes_count=item['likes_seed'],
                    status='ACTIVE',
                )
                resource.save(using=using)
                attached, deduped = attach_validated_files_to_resource(
                    resource=resource,
                    validated_files=validated_files,
                    using=using,
                )
                stats['resources_created'] += 1
                stats['attachments_created'] += attached
                stats['deduped'] += deduped
            finally:
                for fh in opened_handles:
                    try:
                        fh.close()
                    except Exception:
                        pass

    stats['total_resources'] = ResourceContribution.objects.using(using).filter(status='ACTIVE').count()
    return stats


class Command(BaseCommand):
    help = 'Import the bundled LORE question paper archive into PERPETUATE.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--database',
            default='default',
            help='Target database alias (default: default).',
        )

    def handle(self, *args, **options):
        db = options['database']
        stats = seed_lore_data(using=db)
        self.stdout.write(
            self.style.SUCCESS(
                f"[{db}] LORE archive seeded: +{stats['resources_created']} resources, "
                f"+{stats['attachments_created']} attachments ({stats['deduped']} SHA-256 deduped), "
                f"{stats['reattributed']} re-attributed to {LORE_AUTHOR_ENROLLMENT}, "
                f"{stats['skipped_existing']} existing; total active={stats['total_resources']}."
            )
        )
