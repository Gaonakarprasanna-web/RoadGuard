# Generated for RoadGuard repair tracking status labels.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("anomalies", "0007_alter_anomaly_repair_status_and_more"),
    ]

    operations = [
        migrations.AlterField(
            model_name="anomaly",
            name="repair_status",
            field=models.CharField(
                choices=[
                    ("reported", "Reported"),
                    ("verified", "Verified"),
                    ("in_progress", "In Progress"),
                    ("repaired", "Repaired"),
                    ("closed", "Closed"),
                ],
                default="reported",
                max_length=20,
            ),
        ),
        migrations.AlterField(
            model_name="repairstatusupdate",
            name="new_status",
            field=models.CharField(
                choices=[
                    ("reported", "Reported"),
                    ("verified", "Verified"),
                    ("in_progress", "In Progress"),
                    ("repaired", "Repaired"),
                    ("closed", "Closed"),
                ],
                max_length=20,
            ),
        ),
        migrations.AlterField(
            model_name="repairstatusupdate",
            name="previous_status",
            field=models.CharField(
                blank=True,
                choices=[
                    ("reported", "Reported"),
                    ("verified", "Verified"),
                    ("in_progress", "In Progress"),
                    ("repaired", "Repaired"),
                    ("closed", "Closed"),
                ],
                max_length=20,
            ),
        ),
    ]
