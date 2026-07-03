from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("anomalies", "0009_allow_location_pending"),
    ]

    operations = [
        migrations.AlterField(
            model_name="anomaly",
            name="anomaly_type",
            field=models.CharField(
                choices=[
                    ("pothole", "Pothole"),
                    ("crack", "Crack"),
                    ("hump", "Road Hump"),
                    ("road_damage", "Road Damage"),
                ],
                max_length=30,
            ),
        ),
    ]
