# Re-attribute all seeded LORE resources to Abdus Samad Saiyed (2024BCSE065).

from django.contrib.auth.hashers import make_password
from django.db import migrations
from django.db.models import Q

from perpetuate.management.commands.seed_lore_archive import (
    LORE_AUTHOR_EMAIL,
    LORE_AUTHOR_ENROLLMENT,
    LORE_AUTHOR_FIRST_NAME,
    LORE_AUTHOR_JOINING_YEAR,
    LORE_AUTHOR_LAST_NAME,
    LORE_MANIFEST,
)


def attribute_lore_to_author(apps, schema_editor):
    db_alias = schema_editor.connection.alias
    ResourceContribution = apps.get_model('perpetuate', 'ResourceContribution')
    User = apps.get_model('accounts', 'User')

    lore_titles = [item['title'] for item in LORE_MANIFEST]
    qs = ResourceContribution.objects.using(db_alias).filter(title__in=lore_titles)
    if not qs.exists():
        return

    author = (
        User.objects.using(db_alias)
        .filter(Q(enrollment_number=LORE_AUTHOR_ENROLLMENT) | Q(username=LORE_AUTHOR_ENROLLMENT))
        .first()
    )
    if author is None:
        author = User.objects.using(db_alias).create(
            username=LORE_AUTHOR_ENROLLMENT,
            enrollment_number=LORE_AUTHOR_ENROLLMENT,
            first_name=LORE_AUTHOR_FIRST_NAME,
            last_name=LORE_AUTHOR_LAST_NAME,
            email=LORE_AUTHOR_EMAIL,
            password=make_password(None),
            phone_number='9000000065',
            branch='CSE',
            degree='Bachelors',
            joining_year=LORE_AUTHOR_JOINING_YEAR,
            roll_number='065',
            gender='M',
            verified=True,
            is_active=True,
        )

    qs.update(
        contributor_id=author.pk,
        contributor_joining_year=LORE_AUTHOR_JOINING_YEAR,
        is_anonymous=False,
    )


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0026_feedbackattachment'),
        ('perpetuate', '0002_storedfile_resourcecontribution_resourcelike_and_more'),
    ]

    operations = [
        migrations.RunPython(attribute_lore_to_author, migrations.RunPython.noop),
    ]
