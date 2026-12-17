from django.db import migrations
from django.db.models import Count, IntegerField, OuterRef, Subquery, Value
from django.db.models.functions import Coalesce


def reconcile_archive(apps, schema_editor):
    alias = schema_editor.connection.alias
    resources = apps.get_model('perpetuate', 'ResourceContribution').objects.using(alias)
    votes = apps.get_model('perpetuate', 'ResourceLike').objects.using(alias)
    prior_public = list(resources.filter(status__in=('ACTIVE', 'FLAGGED'))
                        .order_by('-likes_count', '-created_at').values_list('pk', flat=True)[:10])
    totals = votes.filter(resource_id=OuterRef('pk')).order_by().values('resource_id')
    totals = totals.annotate(total=Count('pk')).values('total')
    resources.update(likes_count=Coalesce(Subquery(totals, output_field=IntegerField()), Value(0)))

    # Keep the initial samples within the previously public deck.
    if not resources.filter(is_public_sample=True).exists():
        resources.filter(pk__in=prior_public, status='ACTIVE').update(is_public_sample=True)



class Migration(migrations.Migration):
    dependencies = [('perpetuate', '0005_alter_resourcecontribution_contribution_type_and_more')]
    operations = [migrations.RunPython(reconcile_archive, migrations.RunPython.noop)]
