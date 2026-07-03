from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy

from .forms import RoadGuardPasswordResetForm
from .views import (
    about,
    delete_saved_route,
    driver_alert_api,
    edit_profile,
    emergency_event_api,
    home,
    login_success,
    logout_view,
    mark_notifications_read,
    notifications,
    profile,
    report_issue,
    RoadGuardPasswordResetView,
    RoadGuardLoginView,
    route_history_api,
    save_route,
    saved_routes,
    service_worker,
    signup,
    use_saved_route,
    user_dashboard,
)

urlpatterns = [
    path("", home, name="home"),
    path("about/", about, name="about"),
    path("service-worker.js", service_worker, name="service-worker"),
    path("signup/", signup, name="signup"),
    path("login/", RoadGuardLoginView.as_view(), name="login"),
    path("login/success/", login_success, name="login-success"),
    path("logout/", logout_view, name="logout"),
    path(
        "password-reset/",
        RoadGuardPasswordResetView.as_view(
            form_class=RoadGuardPasswordResetForm,
            template_name="core/password_reset_form.html",
            email_template_name="core/password_reset_email.txt",
            subject_template_name="core/password_reset_subject.txt",
            success_url="/password-reset/done/",
        ),
        name="password_reset",
    ),
    path(
        "password-reset/done/",
        auth_views.PasswordResetDoneView.as_view(template_name="core/password_reset_done.html"),
        name="password_reset_done",
    ),
    path(
        "password-reset/<uidb64>/<token>/",
        auth_views.PasswordResetConfirmView.as_view(
            template_name="password_reset_confirm.html",
            success_url=reverse_lazy("login"),
        ),
        name="password_reset_confirm",
    ),
    path(
        "password-reset/complete/",
        auth_views.PasswordResetCompleteView.as_view(template_name="core/password_reset_complete.html"),
        name="password_reset_complete",
    ),
    path("dashboard/me/", user_dashboard, name="user-dashboard"),
    path("profile/", profile, name="profile"),
    path("profile/edit/", edit_profile, name="edit-profile"),
    path(
        "profile/password/",
        auth_views.PasswordChangeView.as_view(
            template_name="core/change_password.html",
            success_url="/profile/",
        ),
        name="change-password",
    ),
    path("routes/", saved_routes, name="saved-routes"),
    path("routes/save/", save_route, name="save-route"),
    path("routes/<int:route_id>/use/", use_saved_route, name="use-saved-route"),
    path("routes/<int:route_id>/delete/", delete_saved_route, name="delete-saved-route"),
    path("report/", report_issue, name="report-issue"),
    path("notifications/", notifications, name="notifications"),
    path("notifications/read/", mark_notifications_read, name="notifications-read"),
    path("api/route-history/", route_history_api, name="api-route-history"),
    path("api/driver-alerts/", driver_alert_api, name="api-driver-alerts"),
    path("api/emergency-events/", emergency_event_api, name="api-emergency-events"),
]
