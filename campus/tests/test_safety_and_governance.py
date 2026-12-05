import io
import os
import shutil
import tempfile
import zipfile
from PIL import Image as PilImage
from django.test import TestCase, Client, override_settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core import mail
from django.contrib.auth import get_user_model
from django.urls import reverse
from accounts.models import FeedbackAttachment, PlatformFeedback, PlatformRuntimeState
from accounts.utils import validate_uploaded_media, validate_uploaded_media_batch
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

    def _make_png(self, name="shot.png", color="green"):
        buf = io.BytesIO()
        PilImage.new("RGB", (12, 12), color=color).save(buf, format="PNG")
        return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")

    def test_multi_extension_and_disguised_upload_hardening(self):
        # Spoofed/dangerous double extensions must be blocked
        for bad_name in ("file.zip.txt", "file.php.png", "shell.phtml.jpg", "fake.pdf.png", "bomb.tar.gz.txt", ".htaccess"):
            candidate = self._make_png(bad_name) if bad_name.endswith(".png") else SimpleUploadedFile(bad_name, b"hello", content_type="text/plain")
            valid, msg = validate_uploaded_media(candidate)
            self.assertFalse(valid, f"Expected {bad_name} to fail validation")

        # Legitimate timestamp/version/log filenames must still pass
        valid_shot = self._make_png("Screenshot 2026-12-01 at 17.04.18.png")
        ok, err = validate_uploaded_media(valid_shot)
        self.assertTrue(ok, f"Legitimate screenshot rejected: {err}")

        valid_pdf = SimpleUploadedFile("cs201.v2.pdf", b"%PDF-1.4\n%%EOF", content_type="application/pdf")
        ok, err = validate_uploaded_media(valid_pdf)
        self.assertTrue(ok, f"Legitimate versioned PDF rejected: {err}")

        valid_log = SimpleUploadedFile("error.log.txt", b"Traceback line 1\nline 2", content_type="text/plain")
        ok, err = validate_uploaded_media(valid_log)
        self.assertTrue(ok, f"Legitimate log txt rejected: {err}")

        # Disguised ZIP archive renamed to .txt must be blocked by magic bytes
        inner_zip = io.BytesIO()
        with zipfile.ZipFile(inner_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("readme.txt", b"hello")
        disguised_txt = SimpleUploadedFile("innocent.txt", inner_zip.getvalue(), content_type="text/plain")
        ok, msg = validate_uploaded_media(disguised_txt)
        self.assertFalse(ok)
        self.assertIn("zip archive", msg.lower())

        # ZIP archive containing multi-extension entry or disguised nested ZIP must be blocked
        bad_zip_buf = io.BytesIO()
        with zipfile.ZipFile(bad_zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("nested.zip.txt", b"plain text")
        ok, msg = validate_uploaded_media(SimpleUploadedFile("logs.zip", bad_zip_buf.getvalue(), content_type="application/zip"))
        self.assertFalse(ok)
        self.assertIn("multi-extension", msg.lower())

        hidden_zip_buf = io.BytesIO()
        with zipfile.ZipFile(hidden_zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("payload.txt", inner_zip.getvalue())
        ok, msg = validate_uploaded_media(SimpleUploadedFile("logs2.zip", hidden_zip_buf.getvalue(), content_type="application/zip"))
        self.assertFalse(ok)
        self.assertIn("nested or disguised", msg.lower())

    def test_profile_photo_rejects_multi_extension_filename(self):
        self.client.force_login(self.student_a)
        evil_photo = self._make_png("avatar.php.png")
        res = self.client.post(
            reverse("profile", args=[self.student_a.enrollment_number]),
            {"profile_photo": evil_photo},
            follow=True,
        )
        self.assertEqual(res.status_code, 200)
        self.student_a.refresh_from_db()
        self.assertFalse(bool(self.student_a.profile_photo))

    def test_multi_attachment_feedback_submit_edit_and_private_media_gate(self):
        tmp_media = tempfile.mkdtemp()
        try:
            with override_settings(MEDIA_ROOT=tmp_media):
                self.client.force_login(self.student_a)
                f1 = self._make_png("shot1.png", color="blue")
                f2 = SimpleUploadedFile("trace.txt", b"NullPointerException at line 42", content_type="text/plain")
                f3 = SimpleUploadedFile("dossier.pdf", b"%PDF-1.4\n%%EOF", content_type="application/pdf")

                res = self.client.post(
                    reverse("feedback_submit"),
                    {
                        "feedback_type": "BUG",
                        "module_category": "COORDINATE",
                        "title": "Multi-attachment bug report",
                        "description": "Attaching 3 diagnostic files together.",
                        "is_private": "1",
                        "attachments": [f1, f2, f3],
                    },
                    follow=True,
                )
                self.assertEqual(res.status_code, 200)

                fb = PlatformFeedback.objects.filter(title="Multi-attachment bug report").first()
                self.assertIsNotNone(fb)
                self.assertEqual(fb.attachments.count(), 3)
                atts = list(fb.attachments.all())
                self.assertEqual([a.original_name for a in atts], ["shot1.png", "trace.txt", "dossier.pdf"])
                # Stored file paths use UUID filenames, not raw multi-dot client paths
                self.assertTrue(atts[0].file.name.startswith("feedback_attachments/"))
                self.assertNotIn("shot1.png", atts[0].file.name)

                # Protected media gate: non-owner blocked, owner & staff allowed
                private_url = atts[0].file.url
                self.client.force_login(self.student_b)
                self.assertEqual(self.client.get(private_url).status_code, 403)
                self.client.force_login(self.staff_user)
                self.assertEqual(self.client.get(private_url).status_code, 200)
                self.client.force_login(self.student_a)
                self.assertEqual(self.client.get(private_url).status_code, 200)

                # Reject adding 3 more when 3 exist (3 + 3 = 6 > 5 max)
                too_many = [self._make_png(f"extra{i}.png") for i in range(3)]
                edit_res = self.client.post(
                    reverse("edit_feedback", args=[fb.id]),
                    {
                        "module_category": "COORDINATE",
                        "title": fb.title,
                        "description": fb.description,
                        "is_private": "1",
                        "attachments": too_many,
                    },
                    follow=True,
                )
                self.assertEqual(edit_res.status_code, 200)
                self.assertEqual(fb.attachments.count(), 3)

                # Remove 1 existing attachment and add 1 new attachment -> stays 3
                remove_id = atts[1].id
                added = self._make_png("shot_new.png", color="yellow")
                edit_ok = self.client.post(
                    reverse("edit_feedback", args=[fb.id]),
                    {
                        "module_category": "COORDINATE",
                        "title": "Updated multi-attachment bug report",
                        "description": fb.description,
                        "is_private": "1",
                        "remove_attachment_ids": [str(remove_id)],
                        "attachments": [added],
                    },
                    follow=True,
                )
                self.assertEqual(edit_ok.status_code, 200)
                fb.refresh_from_db()
                self.assertEqual(fb.title, "Updated multi-attachment bug report")
                self.assertFalse(FeedbackAttachment.objects.filter(id=remove_id).exists())
                self.assertEqual(fb.attachments.count(), 3)

                # Batch limit > 5 files rejected at validator level
                six_files = [self._make_png(f"f{i}.png") for i in range(6)]
                ok, err = validate_uploaded_media_batch(six_files, max_files=5)
                self.assertFalse(ok)
                self.assertIn("at most 5", err)
        finally:
            shutil.rmtree(tmp_media, ignore_errors=True)

    def test_feedback_missing_attachment_file_does_not_emit_broken_img_tags(self):
        tmp_media = tempfile.mkdtemp()
        try:
            with override_settings(MEDIA_ROOT=tmp_media):
                fb = PlatformFeedback.objects.create(
                    user=self.student_a,
                    reported_by=self.student_a,
                    feedback_type="BUG",
                    module_category="COORDINATE",
                    title="Report with missing disk attachment",
                    description="Verifying graceful fallback when media file is absent.",
                    is_private=False,
                    attachment="feedback_attachments/2026/11/missing_legacy.png",
                )
                FeedbackAttachment.objects.create(
                    feedback=fb,
                    file="feedback_attachments/2026/11/missing_multi.png",
                    original_name="missing_multi.png",
                )
                present = self._make_png("present.png", color="green")
                present_att = FeedbackAttachment.objects.create(
                    feedback=fb,
                    file=present,
                    original_name="present.png",
                )

                atts = fb.all_attachments
                self.assertEqual(len(atts), 3)
                by_name = {a["name"]: a for a in atts}
                self.assertFalse(by_name["missing_legacy.png"]["exists"])
                self.assertFalse(by_name["missing_multi.png"]["exists"])
                self.assertTrue(by_name["present.png"]["exists"])

                self.client.force_login(self.student_a)
                tracker_res = self.client.get(reverse("feedback"))
                self.assertEqual(tracker_res.status_code, 200)
                html = tracker_res.content.decode("utf-8")
                self.assertNotIn("missing_legacy.png\"", html)
                self.assertNotIn("missing_multi.png\"", html)
                self.assertIn("File unavailable on server", html)
                self.assertIn(f'src="{present_att.file.url}"', html)
                self.assertIn('loading="lazy"', html)

                edit_res = self.client.get(reverse("edit_feedback", args=[fb.id]))
                self.assertEqual(edit_res.status_code, 200)
                edit_html = edit_res.content.decode("utf-8")
                self.assertIn("Missing on server", edit_html)
                self.assertIn(f'href="{present_att.file.url}"', edit_html)
        finally:
            shutil.rmtree(tmp_media, ignore_errors=True)
