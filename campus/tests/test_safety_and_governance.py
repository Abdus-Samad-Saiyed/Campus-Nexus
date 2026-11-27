import io
import zipfile
from django.test import TestCase, Client
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core import mail
from django.contrib.auth import get_user_model
from django.urls import reverse
from accounts.models import PlatformFeedback, PlatformRuntimeState
from accounts.utils import validate_uploaded_media
from coordinate.models import RideRequest, RideIncidentReport

User = get_user_model()


class SafetyGovernanceAndMediaTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.staff_user = User.objects.create_user(
            enrollment_number="2024ADMIN01",
            username="2024ADMIN01",
            password="AdminPassword123!",
            email="admin@nitsri.ac.in",
            is_staff=True,
            is_superuser=True,
            verified=True
        )
        self.student_a = User.objects.create_user(
            enrollment_number="2024STUDA01",
            username="2024STUDA01",
            password="StudentPass123!",
            email="student_a@nitsri.ac.in",
            first_name="Alice",
            phone_number="9876543211",
            verified=True
        )
        self.student_b = User.objects.create_user(
            enrollment_number="2024STUDB02",
            username="2024STUDB02",
            password="StudentPass123!",
            email="student_b@nitsri.ac.in",
            first_name="Bob",
            phone_number="9876543212",
            verified=True,
            behavior_reports=0
        )
        self.ride = RideRequest.objects.create(
            creator=self.student_b,
            route="NIT_TO_AIRPORT",
            visibility="MIXED",
            departure_time="2026-12-01 10:00:00+05:30",
            total_spots=3,
            status="OPEN"
        )

    def test_media_validation_clean_pdf_and_image(self):
        # Valid small PDF
        pdf_content = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
        pdf_file = SimpleUploadedFile("report.pdf", pdf_content, content_type="application/pdf")
        valid, msg = validate_uploaded_media(pdf_file)
        self.assertTrue(valid, f"PDF failed validation: {msg}")

        # Valid 1x1 PNG image (generated via PIL)
        from PIL import Image
        img_io = io.BytesIO()
        Image.new('RGB', (10, 10), color='red').save(img_io, format='PNG')
        img_file = SimpleUploadedFile("proof.png", img_io.getvalue(), content_type="image/png")
        valid, msg = validate_uploaded_media(img_file)
        self.assertTrue(valid, f"Image failed validation: {msg}")

    def test_media_validation_disallowed_extension(self):
        exe_file = SimpleUploadedFile("payload.exe", b"MZexecutable", content_type="application/x-msdownload")
        valid, msg = validate_uploaded_media(exe_file)
        self.assertFalse(valid)
        self.assertIn("File extension .exe is not permitted", msg)

    def test_media_validation_zipbomb_defense(self):
        # Create a synthetic high-compression zip (>1MB uncompressed with ratio > 10)
        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("huge_file.txt", b"0" * (2 * 1024 * 1024))
        zip_bytes = zip_buf.getvalue()
        zip_file = SimpleUploadedFile("archive.zip", zip_bytes, content_type="application/zip")
        valid, msg = validate_uploaded_media(zip_file)
        self.assertFalse(valid)
        self.assertIn("compression ratio", msg.lower())

    def test_incident_reporting_does_not_auto_strike(self):
        from coordinate.models import RideParticipant
        # Alice is a confirmed participant
        RideParticipant.objects.create(ride=self.ride, user=self.student_a, status='CONFIRMED')
        self.client.force_login(self.student_a)

        # Submit incident report
        res = self.client.post(reverse("report_incident", args=[self.ride.id]), {
            "reported_user": self.student_b.enrollment_number,
            "category": "HARASSMENT",
            "statement": "Inappropriate language during co-passenger chat.",
        }, follow=True)
        self.assertEqual(res.status_code, 200)

        # Confirm incident created
        inc = RideIncidentReport.objects.filter(reported_user=self.student_b).first()
        self.assertIsNotNone(inc)
        self.assertEqual(inc.status, "ESCALATED")
        self.assertFalse(inc.strike_applied)

        # Confirm student B was NOT auto-sanctioned
        self.student_b.refresh_from_db()
        self.assertEqual(self.student_b.behavior_reports, 0)

        # Confirm proctorial email was dispatched
        self.assertGreaterEqual(len(mail.outbox), 1)
        proctor_mail = mail.outbox[-1]
        self.assertIn("Proctorial Escalation", proctor_mail.subject)
        self.assertIn("asaiyed_2024bcse065@nitsri.ac.in", proctor_mail.to)

    def test_admin_incident_resolution_uphold_and_dismiss(self):
        inc = RideIncidentReport.objects.create(
            reference_id="ESC-2026-TEST01",
            ride=self.ride,
            reporter=self.student_a,
            reported_user=self.student_b,
            category="HARASSMENT",
            statement="Test incident statement",
            status="ESCALATED"
        )
        self.client.force_login(self.staff_user)

        # Admin Upholds the report with a strike
        outbox_len_before = len(mail.outbox)
        res = self.client.post(reverse("resolve_incident_report", args=[inc.id]), {
            "decision": "UPHOLD_WITH_STRIKE",
            "apply_strike": "1",
            "reason_preset": "Verifiable Community Guidelines Violation",
            "custom_remarks": "Chat transcripts confirm repeated hostile language."
        }, follow=True)
        self.assertEqual(res.status_code, 200)

        inc.refresh_from_db()
        self.assertEqual(inc.status, "ACTION_TAKEN")
        self.assertEqual(inc.admin_decision, "UPHOLD_WITH_STRIKE")
        self.assertTrue(inc.strike_applied)

        # Student B should now have behavior_reports incremented by 1
        self.student_b.refresh_from_db()
        self.assertEqual(self.student_b.behavior_reports, 1)

        # Reporter should receive formal resolution status email
        self.assertGreater(len(mail.outbox), outbox_len_before)
        reporter_mail = mail.outbox[-1]
        self.assertIn(self.student_a.email, reporter_mail.to)
        self.assertIn("Incident Report Ref: ESC-2026-TEST01", reporter_mail.subject)

    def test_proctorial_routing_and_light_punishment_settings(self):
        self.client.force_login(self.staff_user)

        # Update proctorial routing
        res = self.client.post(reverse("update_proctorial_routing"), {
            "proctorial_routing_to": "proctor1@nitsri.ac.in, proctor2@nitsri.ac.in",
            "proctorial_routing_cc": "chief_warden@nitsri.ac.in",
            "proctorial_routing_bcc": "audit@nitsri.ac.in",
        }, follow=True)
        self.assertEqual(res.status_code, 200)

        to_str = PlatformRuntimeState.objects.filter(key='proctorial_routing_to').values_list('value_text', flat=True).first()
        cc_str = PlatformRuntimeState.objects.filter(key='proctorial_routing_cc').values_list('value_text', flat=True).first()
        bcc_str = PlatformRuntimeState.objects.filter(key='proctorial_routing_bcc').values_list('value_text', flat=True).first()

        self.assertIn("proctor1@nitsri.ac.in", to_str)
        self.assertIn("chief_warden@nitsri.ac.in", cc_str)
        self.assertIn("audit@nitsri.ac.in", bcc_str)

        # Update light punishment settings
        res = self.client.post(reverse("update_light_mode_punishment_settings"), {
            "punishment_enabled": "1",
            "punishment_placement": "top_navbar"
        }, follow=True)
        self.assertEqual(res.status_code, 200)

        enabled_str = PlatformRuntimeState.objects.filter(key='light_mode_punishment_enabled').values_list('value_text', flat=True).first()
        placement_str = PlatformRuntimeState.objects.filter(key='light_mode_punishment_placement').values_list('value_text', flat=True).first()

        self.assertEqual(enabled_str, "true")
        self.assertEqual(placement_str, "top_navbar")

    def test_admin_reset_user_password(self):
        self.client.force_login(self.staff_user)
        # Lock Bob's account
        self.student_b.is_active = False
        self.student_b.save()

        res = self.client.post(reverse("admin_reset_user_password"), {
            "enrollment_number": self.student_b.enrollment_number,
            "new_password": "NewAdminPassword999!",
            "unlock_only": ""
        }, follow=True)
        self.assertEqual(res.status_code, 200)

        self.student_b.refresh_from_db()
        self.assertTrue(self.student_b.is_active)
        self.assertTrue(self.student_b.check_password("NewAdminPassword999!"))
