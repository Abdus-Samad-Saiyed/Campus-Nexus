import io
import os
import tempfile
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase
from django.urls import reverse

from accounts.management.commands.seed_demo_data import (
    DEMO_PASSWORD,
    MATRIX_BRANCHES,
    MATRIX_GENDERS,
    MATRIX_YEARS,
    TEST_DEBUG_ACCOUNTS,
    build_matrix_user_specs,
)
from accounts.models import (
    AccountApplication,
    Announcement,
    DirectMessage,
    Friendship,
    PhysicalVerificationRequest,
    PlatformFeedback,
    User,
)
from coordinate.models import RideRequest


class DemoSeedCommandTests(TestCase):
    """Verify 240-user Bachelors matrix, paired admin/student debug accounts, demo.md, and idempotency."""

    def test_seed_demo_data_matrix_pairs_and_demo_md(self):
        tmp_fd, tmp_md_path = tempfile.mkstemp(suffix=".md")
        os.close(tmp_fd)
        try:
            out = io.StringIO()
            call_command("seed_demo_data", port=8000, demo_md=tmp_md_path, stdout=out)
            output = out.getvalue()
            self.assertIn(DEMO_PASSWORD, output)

            # 1. Verify all 10 paired test/debug accounts (2 of each role x gender + 2 unverified)
            for acc in TEST_DEBUG_ACCOUNTS:
                u = User.objects.get(enrollment_number=acc["enrollment_number"])
                self.assertEqual(u.gender, acc["gender"])
                self.assertEqual(u.verified, acc["verified"])
                self.assertEqual(u.is_staff, acc["is_staff"])
                self.assertEqual(u.is_superuser, acc["is_superuser"])
                self.assertTrue(u.check_password(DEMO_PASSWORD))

            self.assertEqual(
                User.objects.filter(enrollment_number__startswith="20XX", is_superuser=True, gender="M").count(), 2
            )
            self.assertEqual(
                User.objects.filter(enrollment_number__startswith="20XX", is_superuser=True, gender="F").count(), 2
            )
            self.assertEqual(
                User.objects.filter(
                    enrollment_number__startswith="20XX", is_superuser=False, verified=True, gender="M"
                ).count(),
                2,
            )
            self.assertEqual(
                User.objects.filter(
                    enrollment_number__startswith="20XX", is_superuser=False, verified=True, gender="F"
                ).count(),
                2,
            )

            # 2. Verify full 5 x 8 x 2 x 3 = 240 Bachelors ('B') matrix cohort
            matrix_specs = build_matrix_user_specs()
            self.assertEqual(len(matrix_specs), 240)
            matrix_enrs = [s["enrollment_number"] for s in matrix_specs]
            self.assertTrue(all(enr[4] == "B" for enr in matrix_enrs))

            matrix_qs = User.objects.filter(enrollment_number__in=matrix_enrs)
            self.assertEqual(matrix_qs.count(), 240)
            self.assertFalse(matrix_qs.exclude(degree="Bachelors").exists())

            for year in MATRIX_YEARS:
                for branch in MATRIX_BRANCHES:
                    for gender in MATRIX_GENDERS:
                        cell_count = matrix_qs.filter(
                            joining_year=year, branch=branch, gender=gender, degree="Bachelors"
                        ).count()
                        self.assertEqual(
                            cell_count, 3, f"Expected 3 Bachelors users for ({year}, {branch}, {gender})"
                        )

            # 3. Verify demo.md generated with all test/debug credentials
            with open(tmp_md_path, "r", encoding="utf-8") as fh:
                md_text = fh.read()
            self.assertIn("http://localhost:8000/", md_text)
            self.assertIn(DEMO_PASSWORD, md_text)
            self.assertIn("Bachelors (`B`) only", md_text)
            for acc in TEST_DEBUG_ACCOUNTS:
                self.assertIn(acc["enrollment_number"], md_text)

            # 4. Verify seeded social, notices, queue, rides, feedback, accommodate
            self.assertTrue(User.objects.filter(enrollment_number="GUEST_DEMO").exists())
            self.assertGreaterEqual(Friendship.objects.count(), 6)
            self.assertGreaterEqual(DirectMessage.objects.count(), 6)
            self.assertEqual(Announcement.objects.count(), 4)
            self.assertEqual(PhysicalVerificationRequest.objects.filter(status="PENDING").count(), 2)
            self.assertEqual(AccountApplication.objects.count(), 2)
            self.assertGreaterEqual(RideRequest.objects.count(), 6)
            self.assertEqual(PlatformFeedback.objects.count(), 5)

            if connection.vendor == "postgresql":
                from accommodate.models import AccommodationGroup, AccommodationJoinApplication
                self.assertGreaterEqual(AccommodationGroup.objects.count(), 4)
                self.assertEqual(AccommodationJoinApplication.objects.count(), 1)

            # 5. Idempotency check
            call_command("seed_demo_data", port=8000, demo_md=tmp_md_path, stdout=io.StringIO())
            self.assertEqual(User.objects.filter(enrollment_number__in=matrix_enrs).count(), 240)
            self.assertEqual(Announcement.objects.count(), 4)
            self.assertEqual(PlatformFeedback.objects.count(), 5)

            # 6. Login check with both admin and non-admin test accounts
            c_admin = Client()
            self.assertTrue(c_admin.login(enrollment_number="20XXBCSE003", password=DEMO_PASSWORD))
            self.assertEqual(c_admin.get(reverse("dashboard")).status_code, 200)

            c_student = Client()
            self.assertTrue(c_student.login(enrollment_number="2026BITE901", password=DEMO_PASSWORD))
            self.assertEqual(c_student.get(reverse("dashboard")).status_code, 200)

            # 7. --reset cleanly rebuilds demo fixtures
            call_command("seed_demo_data", reset=True, port=8000, demo_md=tmp_md_path, stdout=io.StringIO())
            self.assertEqual(User.objects.filter(enrollment_number__in=matrix_enrs).count(), 240)
            self.assertEqual(PlatformFeedback.objects.count(), 5)
        finally:
            if os.path.exists(tmp_md_path):
                os.remove(tmp_md_path)
