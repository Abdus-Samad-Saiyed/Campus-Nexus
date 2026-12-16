from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('perpetuate', '0003_attribute_lore_to_author')]
    operations = [
        migrations.AddField(
            model_name='resourcecontribution',
            name='is_public_sample',
            field=models.BooleanField(db_index=True, default=False),
        ),
    ]
