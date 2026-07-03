from django.urls import path

from .views import (
    dashboard_page,
    dashboard_stats_api,
    export_anomaly_report_excel,
    export_anomaly_report_pdf,
    review_fake_report,
    update_repair_status,
)

urlpatterns = [
    path("dashboard/", dashboard_page, name="dashboard"),
    path("dashboard/export/pdf/", export_anomaly_report_pdf, name="dashboard-export-pdf"),
    path("dashboard/export/excel/", export_anomaly_report_excel, name="dashboard-export-excel"),
    path("dashboard/anomaly/<int:anomaly_id>/repair/", update_repair_status, name="dashboard-repair-update"),
    path("dashboard/anomaly/<int:anomaly_id>/fake-review/", review_fake_report, name="dashboard-fake-review"),
    path("api/dashboard/stats/", dashboard_stats_api, name="api-dashboard-stats"),
]
