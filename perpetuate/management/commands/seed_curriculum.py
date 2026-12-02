"""Idempotent management command to seed NIT Srinagar B.Tech curriculum into PERPETUATE."""

from django.core.management.base import BaseCommand
from django.db import transaction

from perpetuate.models import (
    CourseOffering,
    Subject,
    SubjectAlias,
    normalize_alias_key,
    normalize_course_code,
    normalize_title_key,
)
from perpetuate.scheme_data import build_scheme_records


def seed_curriculum_data(using: str = 'default') -> dict[str, int]:
    """
    Idempotently upsert all canonical Subjects, CourseOfferings, and SubjectAliases.

    Returns a dictionary of created/updated/total counts.
    """
    subject_specs, offering_specs, alias_specs = build_scheme_records()
    stats = {
        'subjects_created': 0,
        'subjects_updated': 0,
        'offerings_created': 0,
        'offerings_updated': 0,
        'aliases_created': 0,
        'aliases_skipped': 0,
    }

    subject_cache: dict[tuple[str, str], Subject] = {}

    with transaction.atomic(using=using):
        for spec in subject_specs:
            code = normalize_course_code(spec['code'])
            title_norm = normalize_title_key(spec['title'])
            key = (code, title_norm)
            defaults = {
                'title': spec['title'],
                'offering_department': spec['offering_department'],
                'course_kind': spec['course_kind'],
                'is_elective': spec['is_elective'],
                'credits': spec['credits'],
                'is_active': True,
            }
            obj = Subject.objects.using(using).filter(code=code, title_normalized=title_norm).first()
            if obj is None:
                obj = Subject(**defaults, code=code, title_normalized=title_norm)
                obj.save(using=using)
                stats['subjects_created'] += 1
            else:
                changed = False
                for field, value in defaults.items():
                    if getattr(obj, field) != value:
                        setattr(obj, field, value)
                        changed = True
                if changed:
                    obj.save(using=using)
                    stats['subjects_updated'] += 1
            subject_cache[key] = obj

        for spec in offering_specs:
            subj = subject_cache[spec['subject_key']]
            sem = spec['semester']
            lookup = {'subject': subj, 'branch': spec['branch'], 'semester': sem}
            existing = CourseOffering.objects.using(using).filter(**lookup).first()
            if existing is None:
                offering = CourseOffering(
                    subject=subj,
                    branch=spec['branch'],
                    semester=sem,
                    offering_role=spec['offering_role'],
                )
                offering.save(using=using)
                stats['offerings_created'] += 1
            elif existing.offering_role != spec['offering_role']:
                existing.offering_role = spec['offering_role']
                existing.save(using=using)
                stats['offerings_updated'] += 1

        for subj_key, alias_text in alias_specs:
            subj = subject_cache[subj_key]
            norm_key = normalize_alias_key(alias_text)
            if not norm_key:
                continue
            existing = SubjectAlias.objects.using(using).filter(alias_normalized=norm_key).first()
            if existing is not None:
                stats['aliases_skipped'] += 1
                continue
            alias_obj = SubjectAlias(
                subject=subj,
                alias=alias_text,
                alias_normalized=norm_key,
                status='APPROVED',
            )
            alias_obj.save(using=using)
            stats['aliases_created'] += 1

    stats['total_subjects'] = Subject.objects.using(using).count()
    stats['total_offerings'] = CourseOffering.objects.using(using).count()
    stats['total_aliases'] = SubjectAlias.objects.using(using).count()
    return stats


class Command(BaseCommand):
    help = 'Seed canonical NIT Srinagar B.Tech curriculum (Batch 2023 onwards) into PERPETUATE.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--database',
            default='default',
            help='Target database alias to seed (default: default).',
        )

    def handle(self, *args, **options):
        db = options['database']
        stats = seed_curriculum_data(using=db)
        self.stdout.write(
            self.style.SUCCESS(
                f"[{db}] PERPETUATE curriculum seeded: "
                f"{stats['total_subjects']} subjects (+{stats['subjects_created']} new, {stats['subjects_updated']} updated), "
                f"{stats['total_offerings']} offerings (+{stats['offerings_created']} new), "
                f"{stats['total_aliases']} aliases (+{stats['aliases_created']} new)."
            )
        )
