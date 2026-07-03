from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("anomalies", "0008_update_repair_status_labels"),
    ]

    operations = [
        migrations.AlterField(
            model_name="anomaly",
            name="latitude",
            field=models.DecimalField(blank=True, decimal_places=6, max_digits=9, null=True),
        ),
        migrations.AlterField(
            model_name="anomaly",
            name="longitude",
            field=models.DecimalField(blank=True, decimal_places=6, max_digits=9, null=True),
        ),
    ]
