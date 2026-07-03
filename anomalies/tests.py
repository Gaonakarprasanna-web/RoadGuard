import os
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from core.models import NotificationAlert

from .forms import CorporatorForm
from .models import Anomaly, AuthorityNotificationLog, Corporator, RepairFeedback, RoadAuthority
from .services import dispatch_authority_notifications_now, dispatch_corporator_notification_now, find_nearest_corporator, find_nearest_road_authority, send_corporator_email_notification


class NearbyServicesApiTests(SimpleTestCase):
    @patch("anomalies.views.urlopen", side_effect=RuntimeError("network disabled"))
    def test_accepts_zero_and_negative_coordinates(self, _urlopen):
        response = self.client.get(
            reverse("api-nearby-services"),
            {"lat": "0", "lng": "-73.985428", "type": "fuel"},
            secure=True,
        )

        self.assertNotEqual(response.status_code, 400)
        self.assertEqual(response.status_code, 503)

    def test_rejects_out_of_range_coordinates(self):
        response = self.client.get(
            reverse("api-nearby-services"),
            {"lat": "-91", "lng": "0", "type": "fuel"},
            secure=True,
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "lat and lng are required.")


class SaveAnomalyApiTests(TestCase):
    def test_non_object_sensor_payload_is_preserved_without_crashing(self):
        response = self.client.post(
            reverse("api-anomaly-save"),
            {
                "anomaly_type": "pothole",
                "latitude": "12.9716",
                "longitude": "77.5946",
                "sensor_payload": "raw-sensor-value",
            },
            content_type="application/json",
            secure=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])
        anomaly = Anomaly.objects.get(pk=response.json()["id"])
        self.assertEqual(anomaly.sensor_payload["raw_sensor_payload"], "raw-sensor-value")

    def test_near_zero_coordinates_are_geocoded_from_location_text(self):
        with patch.dict(os.environ, {}, clear=True), patch(
            "anomalies.services.urlopen",
            return_value=FakeGeocodeResponse(
                b'[{"lat":"14.963250","lon":"74.710050","display_name":"Karwar Road, Yellapur, Karnataka"}]'
            ),
        ):
            response = self.client.post(
                reverse("api-anomaly-save"),
                {
                    "anomaly_type": "pothole",
                    "latitude": "-0.000006",
                    "longitude": "-0.000005",
                    "road_name": "Karwar Road",
                    "city": "Yellapur",
                },
                content_type="application/json",
                secure=True,
            )

        self.assertEqual(response.status_code, 200)
        anomaly = Anomaly.objects.get(pk=response.json()["id"])
        self.assertEqual(str(anomaly.latitude), "14.963250")
        self.assertEqual(str(anomaly.longitude), "74.710050")
        self.assertEqual(anomaly.sensor_payload["location_status"], "geocoded")

    def test_near_zero_coordinates_without_geocodable_text_are_rejected(self):
        with patch.dict(os.environ, {}, clear=True), patch("anomalies.services.urlopen", return_value=FakeGeocodeResponse(b"[]")):
            response = self.client.post(
                reverse("api-anomaly-save"),
                {
                    "anomaly_type": "pothole",
                    "latitude": "0",
                    "longitude": "0",
                    "road_name": "Unknown",
                },
                content_type="application/json",
                secure=True,
            )

        self.assertEqual(response.status_code, 400)

    def test_live_detection_rejects_demo_location(self):
        response = self.client.post(
            reverse("api-anomaly-save"),
            {
                "anomaly_type": "pothole",
                "source": "live",
                "road_name": "Live Camera Road",
                "city": "Demo City",
            },
            content_type="application/json",
            secure=True,
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("Demo/default location", response.json()["error"])

    def test_live_detection_accepts_manual_location_without_coordinates(self):
        with patch.dict(os.environ, {}, clear=True), patch("anomalies.services.urlopen", return_value=FakeGeocodeResponse(b"[]")):
            response = self.client.post(
                reverse("api-anomaly-save"),
                {
                    "anomaly_type": "crack",
                    "source": "live",
                    "road_name": "MG Road",
                    "city": "Bengaluru",
                    "region": "Ashok Nagar",
                },
                content_type="application/json",
                secure=True,
            )

        self.assertEqual(response.status_code, 200)
        anomaly = Anomaly.objects.get(pk=response.json()["id"])
        self.assertIsNone(anomaly.latitude)
        self.assertEqual(anomaly.road_name, "MG Road")
        self.assertEqual(anomaly.city, "Bengaluru")
        self.assertEqual(anomaly.region, "Ashok Nagar")
        self.assertEqual(anomaly.sensor_payload["location_status"], "manual_location")


class FakeGeocodeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


class RepairFeedbackTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="citizen", password="pass12345")
        self.corporator = Corporator.objects.create(
            name="Yellapur Corporator",
            area="Yellapura",
            email="yellapur@example.com",
            latitude="14.963300",
            longitude="74.710000",
            coverage_radius_m=5000,
        )
        self.anomaly = Anomaly.objects.create(
            anomaly_type=Anomaly.POTHOLE,
            repair_status=Anomaly.REPAIR_REPAIRED,
            latitude="14.963250",
            longitude="74.710050",
            road_name="Karwar Road",
            city="Yellapur",
            reported_by=self.user,
        )

    def test_user_can_submit_repair_feedback_once(self):
        self.client.login(username="citizen", password="pass12345")
        image = SimpleUploadedFile("proof.jpg", b"fake-image", content_type="image/jpeg")

        response = self.client.post(
            reverse("repair-feedback-submit", args=[self.anomaly.id]),
            {
                "rating": "5",
                "satisfaction_status": RepairFeedback.SATISFIED,
                "comment": "Repair looks good.",
                "proof_image": image,
            },
            secure=True,
            follow=True,
        )

        self.assertRedirects(response, "https://testserver" + reverse("history"))
        feedback = RepairFeedback.objects.get(anomaly=self.anomaly, user=self.user)
        self.assertEqual(feedback.rating, 5)
        self.assertEqual(feedback.corporator, self.corporator)
        self.assertTrue(feedback.proof_image)
        self.assertContains(response, "Thank you for your feedback")

        duplicate = self.client.post(
            reverse("repair-feedback-submit", args=[self.anomaly.id]),
            {"rating": "4", "satisfaction_status": RepairFeedback.PARTIALLY_SATISFIED},
            secure=True,
            follow=True,
        )
        self.assertContains(duplicate, "already submitted feedback")
        self.assertEqual(RepairFeedback.objects.filter(anomaly=self.anomaly, user=self.user).count(), 1)

    def test_feedback_requires_completed_repair(self):
        self.client.login(username="citizen", password="pass12345")
        self.anomaly.repair_status = Anomaly.REPAIR_IN_PROGRESS
        self.anomaly.save(update_fields=["repair_status"])

        response = self.client.post(
            reverse("repair-feedback-submit", args=[self.anomaly.id]),
            {"rating": "5", "satisfaction_status": RepairFeedback.SATISFIED},
            secure=True,
            follow=True,
        )

        self.assertContains(response, "Feedback is available after repair is completed")
        self.assertFalse(RepairFeedback.objects.exists())


class AnomalyStatusAccessTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user("citizen", password="pass12345")
        self.staff = User.objects.create_user("admin", password="pass12345", is_staff=True)
        self.anomaly = Anomaly.objects.create(
            anomaly_type=Anomaly.POTHOLE,
            latitude="15.364800",
            longitude="75.129800",
            road_name="Dharwad Main Road",
            city="Dharwad",
        )

    def test_history_toggle_requires_staff(self):
        self.client.login(username="citizen", password="pass12345")

        response = self.client.post(reverse("history-toggle", args=[self.anomaly.id]), secure=True)

        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response.url)
        self.anomaly.refresh_from_db()
        self.assertEqual(self.anomaly.repair_status, Anomaly.REPAIR_REPORTED)

    def test_staff_can_toggle_history_status(self):
        self.client.login(username="admin", password="pass12345")

        response = self.client.post(reverse("history-toggle", args=[self.anomaly.id]), secure=True)

        self.assertEqual(response.status_code, 302)
        self.anomaly.refresh_from_db()
        self.assertEqual(self.anomaly.repair_status, Anomaly.REPAIR_CLOSED)

    def test_resolve_api_requires_staff(self):
        response = self.client.post(reverse("api-anomaly-resolve", args=[self.anomaly.id]), secure=True)

        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response.url)
        self.anomaly.refresh_from_db()
        self.assertEqual(self.anomaly.repair_status, Anomaly.REPAIR_REPORTED)


class ComplaintResponseTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_user(username="admin", password="pass12345", is_staff=True)
        self.corporator_user = get_user_model().objects.create_user(username="corp", password="pass12345", email="corp@example.com")
        self.user = get_user_model().objects.create_user(username="citizen", password="pass12345")
        self.corporator = Corporator.objects.create(
            name="Yellapur Corporator",
            area="Yellapura",
            email="corp@example.com",
            latitude="14.963300",
            longitude="74.710000",
            coverage_radius_m=5000,
        )
        self.anomaly = Anomaly.objects.create(
            anomaly_type=Anomaly.POTHOLE,
            latitude="14.963250",
            longitude="74.710050",
            road_name="Karwar Road",
            city="Yellapur",
            reported_by=self.user,
        )

    def login_as_corporator(self):
        return self.client.post(
            reverse("corporator-login"),
            {"username": "corp", "password": "pass12345"},
            secure=True,
        )

    def test_admin_cannot_accept_complaint_from_admin_side(self):
        self.client.login(username="admin", password="pass12345")

        response = self.client.post(reverse("corporator-complaint-accept", args=[self.anomaly.id]), secure=True)

        self.assertEqual(response.status_code, 403)

    def test_corporator_can_open_public_dashboard_without_admin_access(self):
        self.client.login(username="corp", password="pass12345")

        response = self.client.get(reverse("dashboard"), secure=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Road anomaly overview and reporting metrics.")
        self.assertNotContains(response, "Fake Report Review")

    def test_unlinked_user_gets_corporator_dashboard_guidance_not_403(self):
        self.client.login(username="citizen", password="pass12345")

        response = self.client.get(reverse("corporator-dashboard"), secure=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No corporator profile linked to this account")

    def test_corporator_login_uses_matching_email_and_opens_dashboard(self):
        response = self.login_as_corporator()

        self.assertRedirects(response, reverse("corporator-dashboard"), fetch_redirect_response=False)

    def test_normal_login_does_not_open_corporator_dashboard_even_with_matching_email(self):
        self.client.login(username="corp", password="pass12345")

        response = self.client.get(reverse("corporator-dashboard"), secure=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No corporator profile linked to this account")
        self.assertNotContains(response, f"Welcome, Corporator {self.corporator.name}")

    def test_unmatched_corporator_login_shows_profile_error(self):
        self.corporator.email = "other-corp@example.com"
        self.corporator.save(update_fields=["email"])

        response = self.client.post(
            reverse("corporator-login"),
            {"username": "corp", "password": "pass12345"},
            secure=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No corporator profile linked to this account")

    def test_staff_can_preview_corporator_dashboard_without_actions(self):
        self.client.login(username="admin", password="pass12345")

        response = self.client.get(
            reverse("corporator-dashboard"),
            {"corporator_id": self.corporator.id},
            secure=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "preview only")
        self.assertNotContains(response, "Accept Complaint</button>")

    def test_corporator_can_accept_complaint_and_notify_user(self):
        self.login_as_corporator()

        response = self.client.post(reverse("corporator-complaint-accept", args=[self.anomaly.id]), secure=True, follow=True)

        self.assertContains(response, "Complaint accepted by corporator")
        self.anomaly.refresh_from_db()
        self.assertEqual(self.anomaly.complaint_status, Anomaly.COMPLAINT_ACCEPTED)
        self.assertIsNotNone(self.anomaly.accepted_at)
        self.assertIsNotNone(self.anomaly.corporator_response_time)
        self.assertTrue(
            NotificationAlert.objects.filter(
                user=self.user,
                title="Complaint accepted by corporator",
                message="Complaint accepted by corporator",
            ).exists()
        )

    def test_corporator_can_reject_complaint_with_reason_and_note(self):
        self.login_as_corporator()

        response = self.client.post(
            reverse("corporator-complaint-reject", args=[self.anomaly.id]),
            {
                "rejection_reason": Anomaly.REJECTION_WRONG_LOCATION,
                "corporator_notes": "Outside assigned lane.",
            },
            secure=True,
            follow=True,
        )

        self.assertContains(response, "Complaint rejected: Wrong location")
        self.anomaly.refresh_from_db()
        self.assertEqual(self.anomaly.complaint_status, Anomaly.COMPLAINT_REJECTED)
        self.assertEqual(self.anomaly.rejection_reason, Anomaly.REJECTION_WRONG_LOCATION)
        self.assertEqual(self.anomaly.corporator_notes, "Outside assigned lane.")
        self.assertIsNotNone(self.anomaly.rejected_at)
        self.assertIsNotNone(self.anomaly.corporator_response_time)
        self.assertTrue(NotificationAlert.objects.filter(user=self.user, message="Complaint rejected: Wrong location").exists())

    def test_corporator_can_update_repair_progress(self):
        self.login_as_corporator()

        response = self.client.post(
            reverse("corporator-complaint-progress", args=[self.anomaly.id]),
            {
                "complaint_status": Anomaly.COMPLAINT_IN_PROGRESS,
                "corporator_notes": "Crew assigned.",
                "expected_completion_date": "2026-06-15",
                "after_repair_photo": SimpleUploadedFile("repair.jpg", b"repair-image", content_type="image/jpeg"),
            },
            secure=True,
            follow=True,
        )

        self.assertContains(response, "Complaint progress updated")
        self.anomaly.refresh_from_db()
        self.assertEqual(self.anomaly.complaint_status, Anomaly.COMPLAINT_IN_PROGRESS)
        self.assertEqual(self.anomaly.repair_status, Anomaly.REPAIR_IN_PROGRESS)
        self.assertEqual(self.anomaly.repair_notes, "Crew assigned.")
        self.assertEqual(str(self.anomaly.expected_completion_date), "2026-06-15")
        self.assertTrue(self.anomaly.after_repair_photo.name.startswith("repair_photos/after/"))


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class AuthorityNotificationTests(TestCase):
    def setUp(self):
        self.authority = RoadAuthority.objects.create(
            name="Ward 12 Corporator",
            area="Dharwad Main Road",
            phone_number="+919999999999",
            whatsapp_number="+919999999999",
            email="corporator@example.com",
            latitude="15.364700",
            longitude="75.129900",
            coverage_radius_m=3000,
        )

    def test_matches_nearest_active_authority_inside_coverage(self):
        authority, distance_m = find_nearest_road_authority(15.3648, 75.1298)

        self.assertEqual(authority, self.authority)
        self.assertLess(distance_m, 50)

    def test_matches_nearest_active_corporator_inside_coverage(self):
        corporator, distance_m = find_nearest_corporator(15.3648, 75.1298)

        self.assertEqual(corporator, self.authority)
        self.assertLess(distance_m, 50)

    def test_corporator_area_match_allows_yellapur_spelling_variant(self):
        self.authority.area = "Yellapura 1"
        self.authority.latitude = "14.963300"
        self.authority.longitude = "74.710000"
        self.authority.coverage_radius_m = 3000
        self.authority.save(update_fields=["area", "latitude", "longitude", "coverage_radius_m"])
        anomaly = Anomaly.objects.create(
            anomaly_type=Anomaly.POTHOLE,
            latitude="14.963250",
            longitude="74.710050",
            road_name="Karwar Road",
            city="Yellapur",
        )

        corporator, distance_m = find_nearest_corporator(anomaly.latitude, anomaly.longitude, anomaly=anomaly)

        self.assertEqual(corporator, self.authority)
        self.assertLess(distance_m, 20)

    def test_corporator_area_match_allows_hubli_hubballi_variant(self):
        self.authority.area = "Vidyanagar Hubballi"
        self.authority.latitude = "15.364700"
        self.authority.longitude = "75.129900"
        self.authority.coverage_radius_m = 3000
        self.authority.save(update_fields=["area", "latitude", "longitude", "coverage_radius_m"])
        anomaly = Anomaly.objects.create(
            anomaly_type=Anomaly.CRACK,
            latitude="15.364800",
            longitude="75.129800",
            road_name="Shanti Colony, Vidyanagar",
            city="Hubli",
        )

        corporator, distance_m = find_nearest_corporator(anomaly.latitude, anomaly.longitude, anomaly=anomaly)

        self.assertEqual(corporator, self.authority)
        self.assertLess(distance_m, 50)

    def test_corporator_area_match_chooses_nearest_matching_area(self):
        self.authority.area = "Vidyanagar Hubli"
        self.authority.latitude = "15.364700"
        self.authority.longitude = "75.129900"
        self.authority.coverage_radius_m = 5000
        self.authority.save(update_fields=["area", "latitude", "longitude", "coverage_radius_m"])
        nearer = Corporator.objects.create(
            name="Vidyanagar East Corporator",
            area="Vidyanagar Hubli",
            email="east@example.com",
            latitude="15.364810",
            longitude="75.129810",
            coverage_radius_m=5000,
        )
        Corporator.objects.create(
            name="Yellapur Corporator",
            area="Yellapura 1",
            email="yellapur@example.com",
            latitude="15.364805",
            longitude="75.129805",
            coverage_radius_m=5000,
        )
        anomaly = Anomaly.objects.create(
            anomaly_type=Anomaly.POTHOLE,
            latitude="15.364800",
            longitude="75.129800",
            road_name="Shanti Colony, Vidyanagar",
            city="Hubli",
        )

        corporator, distance_m = find_nearest_corporator(anomaly.latitude, anomaly.longitude, anomaly=anomaly)

        self.assertEqual(corporator, nearer)
        self.assertLess(distance_m, 5)

    def test_corporator_area_match_rejects_unrelated_area_even_when_nearby(self):
        self.authority.area = "Yellapura 1"
        self.authority.latitude = "15.364800"
        self.authority.longitude = "75.129800"
        self.authority.coverage_radius_m = 5000
        self.authority.save(update_fields=["area", "latitude", "longitude", "coverage_radius_m"])
        anomaly = Anomaly.objects.create(
            anomaly_type=Anomaly.POTHOLE,
            latitude="15.364800",
            longitude="75.129800",
            road_name="Shanti Colony, Vidyanagar",
            city="Hubli",
        )

        corporator, distance_m = find_nearest_corporator(anomaly.latitude, anomaly.longitude, anomaly=anomaly)

        self.assertIsNone(corporator)
        self.assertIsNone(distance_m)

    def test_corporator_area_match_does_not_require_gps_radius(self):
        self.authority.area = "Yellapura"
        self.authority.latitude = "15.500000"
        self.authority.longitude = "75.500000"
        self.authority.coverage_radius_m = 100
        self.authority.save(update_fields=["area", "latitude", "longitude", "coverage_radius_m"])
        anomaly = Anomaly.objects.create(
            anomaly_type=Anomaly.POTHOLE,
            latitude="14.963250",
            longitude="74.710050",
            road_name="Karwar Road",
            city="Yellapur",
        )

        corporator, distance_m = find_nearest_corporator(anomaly.latitude, anomaly.longitude, anomaly=anomaly)

        self.assertEqual(corporator, self.authority)
        self.assertGreater(distance_m, self.authority.coverage_radius_m)

    def test_corporator_area_match_works_when_gps_invalid_and_geocode_unavailable(self):
        self.authority.area = "Yellapura"
        self.authority.latitude = "14.963300"
        self.authority.longitude = "74.710000"
        self.authority.coverage_radius_m = 100
        self.authority.save(update_fields=["area", "latitude", "longitude", "coverage_radius_m"])
        anomaly = Anomaly.objects.create(
            anomaly_type=Anomaly.POTHOLE,
            latitude="-0.000006",
            longitude="-0.000005",
            road_name="Karwar Road",
            city="Yellapur",
        )

        with patch.dict(os.environ, {}, clear=True), patch("anomalies.services.urlopen", return_value=FakeGeocodeResponse(b"[]")):
            corporator, distance_m = find_nearest_corporator(anomaly.latitude, anomaly.longitude, anomaly=anomaly)

        self.assertEqual(corporator, self.authority)
        self.assertIsNone(distance_m)

    def test_corporator_notification_geocodes_invalid_anomaly_before_matching_area(self):
        self.authority.area = "Shanti Colony, Vidyanagar, Hubli"
        self.authority.latitude = "14.963250"
        self.authority.longitude = "74.710050"
        self.authority.coverage_radius_m = 200000
        self.authority.save(update_fields=["area", "latitude", "longitude", "coverage_radius_m"])
        yellapur = Corporator.objects.create(
            name="Yellapur Corporator",
            area="Yellapura 1",
            email="yellapur@example.com",
            latitude="14.963300",
            longitude="74.710000",
            coverage_radius_m=3000,
        )
        anomaly = Anomaly.objects.create(
            anomaly_type=Anomaly.POTHOLE,
            severity=Anomaly.LOW,
            latitude="-0.000006",
            longitude="-0.000005",
            road_name="Karwar Road",
            city="Yellapur",
        )

        with patch.dict(os.environ, {}, clear=True), patch(
            "anomalies.services.urlopen",
            return_value=FakeGeocodeResponse(
                b'[{"lat":"14.963250","lon":"74.710050","display_name":"Karwar Road, Yellapur, Karnataka"}]'
            ),
        ):
            result = dispatch_corporator_notification_now(anomaly.id)

        self.assertTrue(result["sent"])
        self.assertEqual(result["corporator_id"], yellapur.id)
        anomaly.refresh_from_db()
        self.assertEqual(str(anomaly.latitude), "14.963250")
        self.assertEqual(str(anomaly.longitude), "74.710050")
        self.assertEqual(mail.outbox[0].to, ["yellapur@example.com"])

    def test_manual_corporator_notification_logs_channels(self):
        anomaly = Anomaly.objects.create(
            anomaly_type=Anomaly.CRACK,
            severity=Anomaly.LOW,
            latitude="15.364800",
            longitude="75.129800",
            road_name="Dharwad Main Road",
        )

        result = dispatch_corporator_notification_now(anomaly.id)

        self.assertTrue(result["sent"])
        self.assertEqual(result["corporator_id"], self.authority.id)
        log = AuthorityNotificationLog.objects.get(anomaly=anomaly, authority=self.authority, channel=AuthorityNotificationLog.EMAIL)
        self.assertEqual(log.status, AuthorityNotificationLog.SENT)
        self.assertEqual(str(log.sent_latitude), "15.364800")
        self.assertEqual(str(log.sent_longitude), "75.129800")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, "RoadGuard Road Anomaly Alert")
        self.assertIn("Exact detected latitude: 15.364800", mail.outbox[0].body)
        self.assertIn("Exact detected longitude: 75.129800", mail.outbox[0].body)
        self.assertIn("https://www.google.com/maps?q=15.364800,75.129800", mail.outbox[0].body)

    def test_corporator_email_rejects_missing_anomaly_location(self):
        anomaly = Anomaly.objects.create(
            anomaly_type=Anomaly.POTHOLE,
            severity=Anomaly.HIGH,
            road_name="Location Pending",
        )

        result = dispatch_corporator_notification_now(anomaly.id)

        self.assertFalse(result["sent"])
        self.assertEqual(result["reason"], "No corporator assigned for this area")
        self.assertTrue(AuthorityNotificationLog.objects.filter(anomaly=anomaly, channel=AuthorityNotificationLog.DASHBOARD).exists())

    def test_corporator_email_sends_when_area_matches_without_valid_coordinates(self):
        self.authority.area = "Yellapura"
        self.authority.email = "yellapur@example.com"
        self.authority.save(update_fields=["area", "email"])
        anomaly = Anomaly.objects.create(
            anomaly_type=Anomaly.POTHOLE,
            severity=Anomaly.LOW,
            latitude="-0.000006",
            longitude="-0.000005",
            road_name="Karwar Road",
            city="Yellapur",
        )

        with patch.dict(os.environ, {}, clear=True), patch("anomalies.services.urlopen", return_value=FakeGeocodeResponse(b"[]")):
            result = dispatch_corporator_notification_now(anomaly.id)

        self.assertTrue(result["sent"])
        self.assertEqual(result["corporator_id"], self.authority.id)
        self.assertIsNone(result["distance_m"])
        self.assertEqual(mail.outbox[0].to, ["yellapur@example.com"])
        self.assertIn("Exact detected latitude: Not available - matched by road/area text", mail.outbox[0].body)
        self.assertIn("Google Maps location link: Not available until valid GPS/geocoding is attached", mail.outbox[0].body)

    def test_corporator_email_rejects_invalid_email(self):
        self.authority.email = "not-an-email"
        self.authority.save(update_fields=["email"])
        anomaly = Anomaly.objects.create(
            anomaly_type=Anomaly.CRACK,
            severity=Anomaly.LOW,
            latitude="15.364800",
            longitude="75.129800",
            road_name="Dharwad Main Road",
        )

        sent, log = send_corporator_email_notification(anomaly, self.authority, admin_message="Please inspect.")

        self.assertFalse(sent)
        self.assertEqual(log.status, AuthorityNotificationLog.FAILED)
        self.assertIn("Invalid corporator email", log.error_message)

    def test_corporator_proxy_excludes_non_corporator_authorities(self):
        RoadAuthority.objects.create(
            name="Municipal Control Room",
            authority_type=RoadAuthority.MUNICIPAL_OFFICE,
            area="Dharwad",
            latitude="15.364700",
            longitude="75.129900",
            coverage_radius_m=3000,
        )

        self.assertEqual(list(Corporator.objects.all()), [self.authority])

    def test_corporator_form_geocodes_area_when_coordinates_are_blank(self):
        form = CorporatorForm(
            data={
                "name": "Ward 14 Corporator",
                "area": "Dharwad Railway Station",
                "phone_number": "+918888888888",
                "email": "ward14@example.com",
                "coverage_radius_m": "2500",
                "is_active": "on",
                "notes": "North side ward",
            }
        )

        with patch.dict(os.environ, {}, clear=True), patch(
            "anomalies.forms.urlopen",
            return_value=FakeGeocodeResponse(b'[{"lat":"15.458900","lon":"75.007800"}]'),
        ):
            self.assertTrue(form.is_valid(), form.errors)
            corporator = form.save()

        self.assertIn("latitude", form.fields)
        self.assertIn("longitude", form.fields)
        self.assertEqual(str(corporator.latitude), "15.458900")
        self.assertEqual(str(corporator.longitude), "75.007800")

    def test_corporator_form_accepts_manual_coordinates_when_geocoder_is_unavailable(self):
        form = CorporatorForm(
            data={
                "name": "Ward 15 Corporator",
                "area": "Shanti Colony Vidyanagar Hubballi",
                "phone_number": "+917777777777",
                "email": "ward15@example.com",
                "latitude": "15.364700",
                "longitude": "75.123400",
                "coverage_radius_m": "2500",
                "is_active": "on",
                "notes": "",
            }
        )

        with patch("anomalies.forms.urlopen", side_effect=RuntimeError("network disabled")):
            self.assertTrue(form.is_valid(), form.errors)
            corporator = form.save()

        self.assertEqual(str(corporator.latitude), "15.364700")
        self.assertEqual(str(corporator.longitude), "75.123400")

    def test_corporator_form_requires_geocodable_area(self):
        form = CorporatorForm(
            data={
                "name": "Ward 99 Corporator",
                "area": "Not a real RoadGuard test place",
                "phone_number": "+917777777777",
                "email": "ward99@example.com",
                "coverage_radius_m": "2500",
                "is_active": "on",
                "notes": "",
            }
        )

        with patch.dict(os.environ, {}, clear=True), patch(
            "anomalies.forms.urlopen",
            return_value=FakeGeocodeResponse(b"[]"),
        ):
            self.assertFalse(form.is_valid())
        self.assertIn("Could not find coordinates", form.non_field_errors()[0])

    def test_dispatch_logs_skipped_provider_channels_and_dashboard_alert(self):
        anomaly = Anomaly.objects.create(
            anomaly_type=Anomaly.POTHOLE,
            severity=Anomaly.HIGH,
            latitude="15.364800",
            longitude="75.129800",
            road_name="Dharwad Main Road",
            city="Dharwad",
        )

        result = dispatch_authority_notifications_now(anomaly.id)

        self.assertTrue(result["sent"])
        self.assertEqual(AuthorityNotificationLog.objects.filter(anomaly=anomaly).count(), 4)
        self.assertEqual(
            AuthorityNotificationLog.objects.get(anomaly=anomaly, channel=AuthorityNotificationLog.WHATSAPP).status,
            AuthorityNotificationLog.SKIPPED,
        )
        self.assertEqual(
            AuthorityNotificationLog.objects.get(anomaly=anomaly, channel=AuthorityNotificationLog.SMS).status,
            AuthorityNotificationLog.SKIPPED,
        )
        self.assertEqual(
            AuthorityNotificationLog.objects.get(anomaly=anomaly, channel=AuthorityNotificationLog.DASHBOARD).status,
            AuthorityNotificationLog.SKIPPED,
        )

    def test_low_severity_anomaly_does_not_notify_authority(self):
        anomaly = Anomaly.objects.create(
            anomaly_type=Anomaly.CRACK,
            severity=Anomaly.LOW,
            latitude="15.364800",
            longitude="75.129800",
            road_name="Dharwad Main Road",
        )

        result = dispatch_authority_notifications_now(anomaly.id)

        self.assertFalse(result["sent"])
        self.assertFalse(AuthorityNotificationLog.objects.filter(anomaly=anomaly).exists())
