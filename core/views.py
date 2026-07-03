from django.db.models import Count
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth import views as auth_views
from django.contrib.auth.views import LoginView
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render, resolve_url
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_POST
import json
from smtplib import SMTPException
from decimal import Decimal, InvalidOperation

from anomalies.models import Anomaly
from anomalies.services import dispatch_danger_alerts, evaluate_fake_report, find_duplicate_anomaly, is_dangerous_pothole, merge_duplicate_anomaly, record_initial_repair_issue
from anomalies.utils import classify_severity, record_anomaly_image_metadata, update_daily_stats

from .forms import ManualIssueReportForm, ProfileForm, RoadGuardAuthenticationForm, SavedRouteForm, SignupForm, UserUpdateForm
from .models import DriverAlertEvent, EmergencyEvent, NotificationAlert, RouteHistory, SavedRoute, UserProfile


def home(request):
    unresolved = Anomaly.objects.exclude(status=Anomaly.FIXED)
    context = {
        "total_anomalies": Anomaly.objects.count(),
        "total_unresolved": unresolved.count(),
        "recent_unresolved": unresolved.order_by("-detected_at")[:5],
        "type_breakdown": list(
            Anomaly.objects.values("anomaly_type").annotate(total=Count("id")).order_by("anomaly_type")
        ),
    }
    return render(request, "core/home.html", context)


def about(request):
    context = {
        "feature_cards": [
            ("AI Detection", "Camera and sensor inputs classify potholes, cracks, and road humps with severity scoring."),
            ("Live Reports", "Camera, upload, and manual reports keep road issue records current."),
            ("Alerting", "Dangerous potholes can trigger dashboard, email, WhatsApp, and voice warnings."),
            ("Alerts", "Dangerous potholes can trigger dashboard, email, WhatsApp, and voice warnings."),
        ],
        "technology_items": [
            "Django for authentication, APIs, anomaly records, reports, and dashboards",
            "Django views and APIs for reporting, alerts, history, and dashboards",
            "AI detection logic for classifying road anomalies and severity",
            "SQLite/PostgreSQL-ready data layer for local and deployed environments",
        ],
    }
    return render(request, "core/about.html", context)


def service_worker(request):
    script = """
const CACHE_NAME = "roadguard-offline-v3";
const APP_SHELL = ["/static/css/app.css"];
const NEVER_CACHE_PATHS = ["/login/", "/logout/", "/dashboard/", "/dashboard/me/", "/profile/", "/notifications/", "/report/"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE_NAME).then((cache) => cache.addAll(APP_SHELL)).catch(() => null));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(
      keys.filter((key) => key !== CACHE_NAME).map((key) => caches.delete(key))
    )).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  if (event.request.method !== "GET") return;
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;
  const isHtmlRequest = event.request.mode === "navigate" || (event.request.headers.get("accept") || "").includes("text/html");
  const shouldBypassCache = isHtmlRequest || NEVER_CACHE_PATHS.some((path) => url.pathname.startsWith(path));
  if (shouldBypassCache) {
    event.respondWith(fetch(event.request));
    return;
  }
  event.respondWith(
    caches.match(event.request).then((cached) => {
      if (cached) return cached;
      return fetch(event.request).then((response) => {
        if (response.ok) {
          const copy = response.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(event.request, copy)).catch(() => null);
        }
        return response;
      }).catch(() => caches.match("/history/"));
    })
  );
});
"""
    return HttpResponse(script, content_type="application/javascript")


def signup(request):
    if request.method == "POST":
        form = SignupForm(request.POST)
        if form.is_valid():
            user = form.save(commit=False)
            user.email = form.cleaned_data["email"]
            user.save()
            UserProfile.objects.update_or_create(
                user=user,
                defaults={
                    "full_name": form.cleaned_data.get("full_name", ""),
                    "city": form.cleaned_data.get("city", ""),
                },
            )
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            messages.success(request, "Welcome to RoadGuard. Your account is ready.")
            return redirect("home")
        messages.error(request, "Please correct the errors below to complete signup.")
    else:
        form = SignupForm()
    return render(request, "core/signup.html", {"form": form})


class RoadGuardLoginView(LoginView):
    template_name = "core/login.html"
    authentication_form = RoadGuardAuthenticationForm

    def form_valid(self, form):
        user = form.get_user()
        login(self.request, user)
        self.request.session["roadguard_login_role"] = "admin" if user.is_staff else "user"
        return redirect("login-success")


def dashboard_redirect_for_user(user):
    if user.is_staff:
        return resolve_url("dashboard")
    return resolve_url("user-dashboard")


class RoadGuardPasswordResetView(auth_views.PasswordResetView):
    def form_valid(self, form):
        try:
            response = super().form_valid(form)
        except (OSError, SMTPException):
            message = "RoadGuard could not send the reset email. Check the Gmail App Password and try again."
            form.add_error(None, message)
            messages.error(self.request, message)
            return self.form_invalid(form)
        messages.success(self.request, "Password reset email sent. Check your inbox or Spam folder.")
        return response


@login_required
def login_success(request):
    return render(
        request,
        "core/login_success.html",
        {"login_redirect_url": dashboard_redirect_for_user(request.user)},
    )


@require_POST
@csrf_protect
def logout_view(request):
    if request.user.is_authenticated:
        logout(request)
    request.session.flush()
    return redirect("login")


@login_required
def user_dashboard(request):
    user_reports = Anomaly.objects.filter(reported_by=request.user)
    saved_routes = request.user.saved_routes.all()[:5]
    notifications = request.user.notifications.all()[:5]
    context = {
        "open_reports": user_reports.exclude(status=Anomaly.FIXED).count(),
        "resolved_reports": user_reports.filter(status=Anomaly.FIXED).count(),
        "saved_route_count": request.user.saved_routes.count(),
        "unread_count": request.user.notifications.filter(is_read=False).count(),
        "reward_points": (
            user_reports.count() * 10
            + user_reports.filter(status=Anomaly.FIXED).count() * 25
            + user_reports.filter(severity=Anomaly.HIGH).count() * 15
        ),
        "recent_reports": user_reports[:6],
        "saved_routes": saved_routes,
        "route_history": request.user.route_history.all()[:5],
        "notifications": notifications,
    }
    return render(request, "core/user_dashboard.html", context)


@login_required
def profile(request):
    profile_obj, _ = UserProfile.objects.get_or_create(user=request.user)
    return render(request, "core/profile.html", {"profile": profile_obj})


@login_required
def edit_profile(request):
    profile_obj, _ = UserProfile.objects.get_or_create(user=request.user)
    if request.method == "POST":
        user_form = UserUpdateForm(request.POST, instance=request.user)
        profile_form = ProfileForm(request.POST, request.FILES, instance=profile_obj)
        if user_form.is_valid() and profile_form.is_valid():
            user_form.save()
            profile_form.save()
            messages.success(request, "Profile updated.")
            return redirect("profile")
    else:
        user_form = UserUpdateForm(instance=request.user)
        profile_form = ProfileForm(instance=profile_obj)
    return render(request, "core/edit_profile.html", {"user_form": user_form, "profile_form": profile_form})


@login_required
def saved_routes(request):
    if request.method == "POST":
        form = SavedRouteForm(request.POST)
        if form.is_valid():
            route = form.save(commit=False)
            route.user = request.user
            route.save()
            messages.success(request, "Route saved.")
            return redirect("saved-routes")
    else:
        form = SavedRouteForm()
    return render(
        request,
        "core/saved_routes.html",
        {
            "form": form,
            "routes": request.user.saved_routes.all(),
            "route_history": request.user.route_history.all()[:20],
        },
    )


@login_required
@require_POST
def save_route(request):
    form = SavedRouteForm(request.POST)
    if form.is_valid():
        route = form.save(commit=False)
        route.user = request.user
        route.save()
        messages.success(request, "Route saved to your account.")
    else:
        messages.error(request, "Enter a route name, start, and destination before saving.")
    return redirect("map")


@login_required
@require_POST
def use_saved_route(request, route_id):
    route = get_object_or_404(SavedRoute, pk=route_id, user=request.user)
    route.last_used_at = timezone.now()
    route.save(update_fields=["last_used_at"])
    messages.info(request, "Map navigation has been removed. The saved route was marked as used.")
    return redirect("saved-routes")


@login_required
@require_POST
def delete_saved_route(request, route_id):
    route = get_object_or_404(SavedRoute, pk=route_id, user=request.user)
    route.delete()
    messages.success(request, "Saved route deleted.")
    return redirect("saved-routes")


@login_required
def report_issue(request):
    profile_obj, _ = UserProfile.objects.get_or_create(user=request.user)
    if not profile_obj.can_submit_reports:
        message = "Your account has been banned due to repeated fake reports." if profile_obj.is_banned else "Your account is temporarily suspended from submitting reports."
        messages.error(request, message)
        return redirect("user-dashboard")

    if request.method == "POST":
        form = ManualIssueReportForm(request.POST, request.FILES)
        if form.is_valid():
            anomaly = form.save(commit=False)
            anomaly.reported_by = request.user
            anomaly.source = "user_report"
            anomaly.confidence_score = 1
            if not form.cleaned_data.get("severity"):
                anomaly.severity = classify_severity(anomaly.anomaly_type, anomaly.confidence_score)
            anomaly.status = Anomaly.PENDING
            duplicate, duplicate_distance = find_duplicate_anomaly(anomaly)
            if duplicate:
                duplicate.reported_by = duplicate.reported_by or request.user
                anomaly = merge_duplicate_anomaly(duplicate, anomaly, duplicate_distance)
                message = "This looks like a duplicate road issue, so RoadGuard merged it with the existing complaint."
            else:
                anomaly.save()
                record_initial_repair_issue(anomaly, changed_by=request.user)
                message = "Road issue reported. It is now available in history and dashboards."
            record_anomaly_image_metadata(anomaly)
            evaluate_fake_report(anomaly, duplicate=duplicate, duplicate_distance=duplicate_distance)
            if anomaly.fake_review_status == Anomaly.REVIEW_POSSIBLE_FAKE:
                message = "Road issue submitted and flagged for admin review before final approval."
            NotificationAlert.objects.create(
                user=request.user,
                title="Road issue complaint tracked",
                message=f"Your {anomaly.get_anomaly_type_display().lower()} complaint near {anomaly.road_name or 'the selected location'} is {anomaly.get_status_display().lower()}.",
                level=NotificationAlert.SUCCESS,
                related_anomaly=anomaly,
            )
            update_daily_stats()
            if is_dangerous_pothole(anomaly):
                dispatch_danger_alerts(anomaly)
            messages.success(request, message)
            return redirect("user-dashboard")
    else:
        form = ManualIssueReportForm()
    return render(request, "core/report_issue.html", {"form": form})


@login_required
def notifications(request):
    return render(request, "core/notifications.html", {"notifications": request.user.notifications.all()})


@login_required
@require_POST
def mark_notifications_read(request):
    request.user.notifications.filter(is_read=False).update(is_read=True)
    messages.success(request, "Notifications marked as read.")
    return redirect("notifications")


@login_required
@require_POST
def route_history_api(request):
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "error": "Invalid JSON."}, status=400)

    start_label = str(payload.get("start_label", "")).strip()
    destination_label = str(payload.get("destination_label", "")).strip()
    if not start_label or not destination_label:
        return JsonResponse({"ok": False, "error": "Start and destination are required."}, status=400)

    RouteHistory.objects.create(
        user=request.user,
        start_label=start_label,
        destination_label=destination_label,
        distance_km=payload.get("distance_km") or None,
        warning_count=positive_int(payload.get("warning_count")),
    )
    return JsonResponse({"ok": True})


def positive_int(value, default=0):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return parsed if parsed >= 0 else default


def decimal_or_none(value):
    try:
        return None if value in (None, "") else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


@csrf_exempt
@require_POST
def driver_alert_api(request):
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "error": "Invalid JSON."}, status=400)

    message = str(payload.get("message", "")).strip()
    if not message:
        return JsonResponse({"ok": False, "error": "Alert message is required."}, status=400)

    event = DriverAlertEvent.objects.create(
        user=request.user if request.user.is_authenticated else None,
        alert_type=str(payload.get("alert_type", "navigation")).strip()[:60],
        message=message,
        latitude=decimal_or_none(payload.get("latitude")),
        longitude=decimal_or_none(payload.get("longitude")),
        route_label=str(payload.get("route_label", "")).strip()[:320],
    )
    return JsonResponse({"ok": True, "id": event.id})


@csrf_exempt
@require_POST
def emergency_event_api(request):
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "error": "Invalid JSON."}, status=400)

    event = EmergencyEvent.objects.create(
        user=request.user if request.user.is_authenticated else None,
        event_type=str(payload.get("event_type", "sos")).strip()[:60],
        message=str(payload.get("message", "")).strip(),
        latitude=decimal_or_none(payload.get("latitude")),
        longitude=decimal_or_none(payload.get("longitude")),
        destination_label=str(payload.get("destination_label", "")).strip()[:160],
    )
    return JsonResponse({"ok": True, "id": event.id})
