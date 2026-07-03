from django.contrib import admin

from .models import NotificationAlert, RouteHistory, SavedRoute, UserProfile


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "full_name", "city", "phone", "account_status", "suspension_until", "wants_email_alerts", "updated_at")
    list_filter = ("account_status", "wants_email_alerts")
    search_fields = ("user__username", "user__email", "full_name", "city", "phone")
    actions = ("mark_active", "mark_warned", "mark_suspended", "mark_banned")

    @admin.action(description="Set selected users active")
    def mark_active(self, request, queryset):
        queryset.update(account_status=UserProfile.ACTIVE, suspension_until=None, account_status_reason="")

    @admin.action(description="Warn selected users")
    def mark_warned(self, request, queryset):
        queryset.update(account_status=UserProfile.WARNED, account_status_reason="Warned by admin for suspicious report activity.")

    @admin.action(description="Suspend selected users")
    def mark_suspended(self, request, queryset):
        queryset.update(account_status=UserProfile.SUSPENDED, account_status_reason="Temporarily suspended by admin for suspicious report activity.")

    @admin.action(description="Ban selected users")
    def mark_banned(self, request, queryset):
        queryset.update(account_status=UserProfile.BANNED, suspension_until=None, account_status_reason="Your account has been banned due to repeated fake reports.")


@admin.register(SavedRoute)
class SavedRouteAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "start_label", "destination_label", "created_at", "last_used_at")
    list_filter = ("created_at",)
    search_fields = ("name", "user__username", "start_label", "destination_label")


@admin.register(NotificationAlert)
class NotificationAlertAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "level", "is_read", "created_at")
    list_filter = ("level", "is_read", "created_at")
    search_fields = ("title", "message", "user__username")


@admin.register(RouteHistory)
class RouteHistoryAdmin(admin.ModelAdmin):
    list_display = ("user", "start_label", "destination_label", "distance_km", "warning_count", "navigated_at")
    list_filter = ("navigated_at",)
    search_fields = ("user__username", "start_label", "destination_label")

# Register your models here.
