import json

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from anomalies.models import Corporator

from .models import RouteHistory


class SignupValidationTests(TestCase):
    def signup_data(self, username):
        return {
            "username": username,
            "email": f"{username.replace('_', '')}@example.com",
            "full_name": "Road User",
            "city": "Hubli",
            "password1": "RoadGuardPass123!",
            "password2": "RoadGuardPass123!",
        }

    def test_signup_allows_letters_only_username(self):
        response = self.client.post(reverse("signup"), data=self.signup_data("prasanna"), secure=True)

        self.assertEqual(response.status_code, 302)
        self.assertTrue(get_user_model().objects.filter(username="prasanna").exists())

    def test_signup_rejects_username_with_numbers(self):
        response = self.client.post(reverse("signup"), data=self.signup_data("abc07"), secure=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Username can contain only letters.")
        self.assertFalse(get_user_model().objects.filter(username="abc07").exists())

    def test_signup_rejects_username_with_special_characters(self):
        response = self.client.post(reverse("signup"), data=self.signup_data("abc_123"), secure=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Username can contain only letters.")
        self.assertFalse(get_user_model().objects.filter(username="abc_123").exists())


class RouteHistoryApiTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="route-user",
            password="route-pass",
        )
        self.client.force_login(self.user)

    def test_invalid_warning_count_defaults_to_zero(self):
        response = self.client.post(
            reverse("api-route-history"),
            data=json.dumps(
                {
                    "start_label": "Hubli",
                    "destination_label": "Dharwad",
                    "warning_count": "many",
                }
            ),
            content_type="application/json",
            secure=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])
        self.assertEqual(RouteHistory.objects.get().warning_count, 0)


class LoginRedirectTests(TestCase):
    def test_admin_login_success_redirects_to_admin_dashboard(self):
        user = get_user_model().objects.create_user(username="admin", password="pass12345", is_staff=True)
        self.client.force_login(user)

        response = self.client.get(reverse("login-success"), secure=True)

        self.assertContains(response, reverse("dashboard"))

    def test_normal_login_success_redirects_matching_corporator_email_to_user_dashboard(self):
        user = get_user_model().objects.create_user(username="corp", password="pass12345", email="corp@example.com")
        Corporator.objects.create(
            name="Area Corporator",
            area="Ward 1",
            email="corp@example.com",
            latitude="14.963300",
            longitude="74.710000",
        )
        self.client.force_login(user)

        response = self.client.get(reverse("login-success"), secure=True)

        self.assertContains(response, reverse("user-dashboard"))


class PublicDashboardTests(TestCase):
    def test_dashboard_opens_without_login(self):
        response = self.client.get(reverse("dashboard"), secure=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Road anomaly overview and reporting metrics.")
        self.assertNotContains(response, "Export PDF")

    def test_dashboard_stats_api_opens_without_login(self):
        response = self.client.get(reverse("api-dashboard-stats"), secure=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("summary", response.json())
        self.assertNotContains(response, reverse("corporator-dashboard"))

    def test_normal_user_login_success_redirects_to_user_dashboard(self):
        user = get_user_model().objects.create_user(username="citizen", password="pass12345", email="citizen@example.com")
        self.client.force_login(user)

        response = self.client.get(reverse("login-success"), secure=True)

        self.assertContains(response, reverse("user-dashboard"))
