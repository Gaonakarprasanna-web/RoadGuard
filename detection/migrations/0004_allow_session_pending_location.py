from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("detection", "0003_rename_detection_v_session_7c720c_idx_detection_v_session_043783_idx_and_more"),
    ]

    operations = [
        migrations.AlterField(
            model_name="detectionsession",
            name="start_latitude",
            field=models.DecimalField(blank=True, decimal_places=6, max_digits=9, null=True),
        ),
        migrations.AlterField(
            model_name="detectionsession",
            name="start_longitude",
            field=models.DecimalField(blank=True, decimal_places=6, max_digits=9, null=True),
        ),
    ]
