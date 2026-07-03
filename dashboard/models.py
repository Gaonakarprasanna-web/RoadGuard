from django.db import models


class DailyStats(models.Model):
    date = models.DateField()
    anomaly_type = models.CharField(max_length=30)
    is_resolved = models.BooleanField(default=False)
    total_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-date", "anomaly_type"]
        indexes = [models.Index(fields=["date", "anomaly_type", "is_resolved"])]

    def __str__(self):
        status = "resolved" if self.is_resolved else "unresolved"
        return f"{self.date} - {self.anomaly_type} - {status}"
