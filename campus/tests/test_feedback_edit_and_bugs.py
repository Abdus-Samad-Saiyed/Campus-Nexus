from unittest.mock import patch

from django.conf import settings
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import AuditEvent, DirectMessage, DirectMessageReport, Friendship, PlatformFeedback, User, WebPushSubscription
from accounts.demo import ensure_guest_demo_ready


class FeedbackEditPermissionsAndLockTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="2024BCSE201",
            enrollment_number="2024BCSE201",
            email="owner201@nitsri.ac.in",
            phone_number="+919900112201",
            password="StrongPass!123",
            first_name="Owner",
            last_name="Student",
            verified=True,
        )
        self.other = User.objects.create_user(
            username="2024BCSE202",
            enrollment_number="2024BCSE202",
            email="other202@nitsri.ac.in",
            phone_number="+919900112202",
            password="StrongPass!123",
            first_name="Other",
            last_name="Student",
            verified=True,
        )
        self.admin = User.objects.create_user(
            username="2024BCSE299",
            enrollment_number="2024BCSE299",
            email="admin299@nitsri.ac.in",
            phone_number="+919900112299",
            password="StrongPass!123",
            first_name="Admin",
            last_name="User",
            is_staff=True,
            is_superuser=True,
            verified=True,
        )
        self.open_bug = PlatformFeedback.objects.create(
            user=self.owner,
            reported_by=self.owner,
            submitter_name="Owner Student",
            submitter_contact="2024BCSE201",
            feedback_type="BUG",
            module_category="UI_UX",
            title="Initial open bug",
            description="Details of open bug",
            status="OPEN",
        )
        self.resolved_bug = PlatformFeedback.objects.create(
            user=self.owner,
            reported_by=self.owner,
            submitter_name="Owner Student",
            submitter_contact="2024BCSE201",
            feedback_type="BUG",
            module_category="OTHER",
            title="Already resolved bug",
            description="Immutable resolved report",
            status="RESOLVED",
        )
        self.anon_bug = PlatformFeedback.objects.create(
            user=None,
            reported_by=None,
            submitter_name="Anonymous",
            submitter_contact="",
            feedback_type="BUG",
            title="Anonymous bug",
            description="No linked owner",
            status="OPEN",
        )

    def test_public_contact_hidden_and_private_reports_excluded_from_rankings(self):
        PlatformFeedback.objects.create(
            submitter_name='Hidden Reporter', is_private=True, feedback_type='BUG',
            title='Confidential title', description='Confidential description', status='RESOLVED',
        )
        self.assertNotContains(self.client.get(reverse('feedback')), self.owner.enrollment_number)
        self.assertNotContains(self.client.get(reverse('landing')), 'Hidden Reporter')
        self.assertContains(self.client.get('/learn-more/'), 'What Happened to My SMS Verification Code?')

    def test_new_bug_is_queued_and_sync_only_sends_internal_reference(self):
        from accounts.management.commands.sync_bug_issues import deliver
        from accounts.models import BugIssueDelivery

        response = self.client.post(reverse('report_bug'), {
            'feedback_type': 'BUG', 'title': 'Sensitive title',
            'description': 'Confidential report text', 'is_private': '1',
        })
        self.assertEqual(response.status_code, 302)
        delivery = BugIssueDelivery.objects.get()
        with patch('accounts.management.commands.sync_bug_issues.github', return_value={'number': 17}) as send:
            deliver(delivery.pk, 'nexus/private', 'mock-token', 'nexus-test')
            deliver(delivery.pk, 'nexus/private', 'mock-token', 'nexus-test')
        send.assert_called_once()
        payload = send.call_args.args[2]
        self.assertIn(f'nexus-test-BUG-{delivery.feedback_id}', payload['title'])
        self.assertNotIn('Sensitive title', str(payload))
        self.assertNotIn('Confidential report text', str(payload))
        delivery.refresh_from_db()
        self.assertEqual(delivery.issue_number, 17)

    def test_owner_can_edit_open_report_and_non_owner_blocked(self):
        self.client.force_login(self.owner)
        res = self.client.get(reverse("edit_feedback", args=[self.open_bug.id]))
        self.assertEqual(res.status_code, 200)

        post_res = self.client.post(reverse("edit_feedback", args=[self.open_bug.id]), {
            "title": "Updated open bug",
            "description": "Clarified repro steps",
            "module_category": "COORDINATE",
            "is_private": "1",
        })
        self.assertEqual(post_res.status_code, 302)
        self.open_bug.refresh_from_db()
        self.assertEqual(self.open_bug.title, "Updated open bug")
        self.assertEqual(self.open_bug.module_category, "COORDINATE")
        self.assertTrue(self.open_bug.is_private)

        # Non-owner cannot view or post edits
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("edit_feedback", args=[self.open_bug.id])).status_code, 403)
        self.assertEqual(
            self.client.post(reverse("edit_feedback", args=[self.open_bug.id]), {
                "title": "Hijacked title",
                "description": "Hijacked desc",
            }).status_code,
            403,
        )
        # Non-owner also cannot edit anonymous reports
        self.assertEqual(self.client.get(reverse("edit_feedback", args=[self.anon_bug.id])).status_code, 403)

    def test_resolved_report_cannot_be_edited_even_by_admin(self):
        for actor in (self.owner, self.admin):
            self.client.force_login(actor)
            get_res = self.client.get(reverse("edit_feedback", args=[self.resolved_bug.id]))
            self.assertEqual(get_res.status_code, 302)

            post_res = self.client.post(reverse("edit_feedback", args=[self.resolved_bug.id]), {
                "title": "Tampered resolved bug",
                "description": "Should be rejected",
                "module_category": "SECURITY",
            })
            self.assertEqual(post_res.status_code, 403)

        self.resolved_bug.refresh_from_db()
        self.assertEqual(self.resolved_bug.title, "Already resolved bug")

    def test_feedback_tracker_hides_edit_button_on_resolved_and_non_owned_reports(self):
        self.client.force_login(self.other)
        html = self.client.get(reverse("feedback")).content.decode("utf-8")
        self.assertNotIn(reverse("edit_feedback", args=[self.open_bug.id]), html)
        self.assertNotIn(reverse("edit_feedback", args=[self.resolved_bug.id]), html)

        self.client.force_login(self.owner)
        html_owner = self.client.get(reverse("feedback")).content.decode("utf-8")
        self.assertIn(reverse("edit_feedback", args=[self.open_bug.id]), html_owner)
        self.assertNotIn(reverse("edit_feedback", args=[self.resolved_bug.id]), html_owner)

        self.client.force_login(self.admin)
        html_admin = self.client.get(reverse("feedback")).content.decode("utf-8")
        self.assertIn(reverse("edit_feedback", args=[self.open_bug.id]), html_admin)
        self.assertNotIn(reverse("edit_feedback", args=[self.resolved_bug.id]), html_admin)

    def test_guest_demo_cannot_edit_any_report(self):
        self.client.get("/demo/")
        res_get = self.client.get(reverse("edit_feedback", args=[self.open_bug.id]))
        res_post = self.client.post(reverse("edit_feedback", args=[self.open_bug.id]), {
            "title": "Guest overwrite",
            "description": "Blocked",
        })
        self.assertEqual(res_get.status_code, 403)
        self.assertEqual(res_post.status_code, 403)


class RoutingPushAndDiscoveryTests(TestCase):
    def setUp(self):
        self.u1 = User.objects.create_user(
            username="2024BCSE301",
            enrollment_number="2024BCSE301",
            email="u301@nitsri.ac.in",
            phone_number="+919900113301",
            password="StrongPass!123",
            first_name="Alice",
            last_name="One",
            verified=True,
        )
        self.u2 = User.objects.create_user(
            username="2024BCSE302",
            enrollment_number="2024BCSE302",
            email="u302@nitsri.ac.in",
            phone_number="+919900113302",
            password="StrongPass!123",
            first_name="Bob",
            last_name="Two",
            verified=True,
        )

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_dm_report_dispatches_proctorial_email(self):
        Friendship.objects.create(user1=self.u1, user2=self.u2)
        DirectMessage.objects.create(sender=self.u2, recipient=self.u1, content="Test abusive dm")
        self.client.force_login(self.u1)
        res = self.client.post(reverse("report_direct_chat", args=[self.u2.enrollment_number]), {
            "reason_category": "HARASSMENT",
            "statement": "Student sent harassment message",
            "share_transcript": "on",
            "transcript_timeframe": "24H",
        })
        self.assertEqual(res.status_code, 302)
        self.assertEqual(DirectMessageReport.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Proctorial Escalation", mail.outbox[0].subject)

    def test_email_fallback_logs_audit_event_on_smtp_failure(self):
        from campus.operations import _send_email_with_fallback
        with patch("django.core.mail.EmailMultiAlternatives.send", side_effect=RuntimeError("550 5.4.5 Daily quota")):
            ok = _send_email_with_fallback(
                subject="Test",
                text_body="Body",
                html_body="<p>Body</p>",
                to_list=["admin@nitsri.ac.in"],
                context_ref="DMR-TESTFAIL",
            )
        self.assertFalse(ok)
        self.assertTrue(AuditEvent.objects.filter(event_type="EMAIL_DELIVERY_FAILED", target_id="DMR-TESTFAIL").exists())

    def test_webpush_test_and_passkey_telemetry_endpoints(self):
        self.client.force_login(self.u1)
        no_sub = self.client.post(reverse("api_webpush_test"))
        self.assertEqual(no_sub.status_code, 200)
        self.assertEqual(no_sub.json()["status"], "no_subscription")

        WebPushSubscription.objects.create(
            user=self.u1,
            endpoint="https://push.example/sub1",
            p256dh="key1",
            auth="auth1",
        )
        with patch("accounts.notifications.dispatch_web_push") as mock_push:
            ok_sub = self.client.post(reverse("api_webpush_test"))
            self.assertEqual(ok_sub.status_code, 200)
            self.assertEqual(ok_sub.json()["subscription_count"], 1)
            mock_push.assert_called_once()

        # Passkey error telemetry works for both authenticated register & anonymous login
        t1 = self.client.post(
            reverse("log_passkey_telemetry"),
            data='{"flow":"register","error_name":"NotReadableError","platform":"Android"}',
            content_type="application/json",
        )
        self.assertEqual(t1.status_code, 200)
        self.assertEqual(t1.json()["flow"], "register")

        self.client.logout()
        t2 = self.client.post(
            reverse("log_passkey_telemetry"),
            data='{"flow":"login","error_name":"UnknownError","platform":"Android"}',
            content_type="application/json",
        )
        self.assertEqual(t2.status_code, 200)
        self.assertEqual(t2.json()["flow"], "login")

    def test_crawler_sitemap_demo_and_agent_email_login(self):
        ensure_guest_demo_ready()
        sm = self.client.get("/sitemap.xml")
        self.assertEqual(sm.status_code, 200)
        self.assertIn("<urlset", sm.content.decode("utf-8"))

        rb = self.client.get("/robots.txt").content.decode("utf-8")
        self.assertIn("/demo/", rb)
        self.assertIn("Allow: /api/v1/auth/login/", rb)

        al = self.client.get("/.well-known/assetlinks.json")
        self.assertEqual(al.status_code, 200)
        self.assertEqual(al.json(), [])

        demo_res = self.client.get("/demo/?next=/accommodate/")
        self.assertEqual(demo_res.status_code, 302)
        self.assertEqual(demo_res["Location"], "/accommodate/")

        api_res = self.client.post(
            "/api/v1/auth/login/",
            data='{"email": "u301@nitsri.ac.in", "password": "StrongPass!123"}',
            content_type="application/json",
        )
        self.assertEqual(api_res.status_code, 200)
        self.assertEqual(api_res.json()["data"]["token_type"], "Bearer")

    def test_accommodate_my_applications_renders_consolidated_hub(self):
        self.client.force_login(self.u1)
        with patch(
            "accommodate.views.application_views.get_user_memberships",
            return_value={"active_memberships": [], "past_memberships": []},
        ), patch(
            "accommodate.views.application_views.get_user_applications",
            return_value=[],
        ):
            res = self.client.get(reverse("accommodate:my_applications"))
        self.assertEqual(res.status_code, 200)
        self.assertIn("Submitted Join Applications", res.content.decode("utf-8"))

    def test_mobile_and_light_mode_regression_guards(self):
        css_text = (settings.BASE_DIR / "static" / "css" / "main.css").read_text(encoding="utf-8")
        self.assertIn(".min-w-0", css_text)
        self.assertIn("body:has(#backToTopBtn) .footer-custom", css_text)
        self.assertIn('[data-bs-theme="light"] .alert-danger', css_text)
        self.assertIn(".clean-chip-scroller", css_text)

        self.client.force_login(self.u1)
        settings_html = self.client.get(reverse("account_settings")).content.decode("utf-8")
        self.assertIn('[data-bs-theme="light"] .settings-card', settings_html)
        self.assertIn("col-6 col-sm-auto", settings_html)

        learn_more_html = self.client.get("/learn-more/passkeys/").content.decode("utf-8")
        self.assertIn("flex-grow-1 min-w-0", learn_more_html)
        self.assertIn("text-wrap", learn_more_html)

    def test_seo_meta_health_html_and_ops_regressions(self):
        import re
        from campus.consumers import OperationsConsumer
        from campus.learn_more import LEARN_MORE_TOPICS

        # #36: Unauthenticated /health/ HTML hides traffic telemetry cards
        self.client.logout()
        health_html = self.client.get("/health/?format=html", HTTP_ACCEPT="text/html").content.decode("utf-8")
        self.assertNotIn("Live Server Traffic & Runtime Telemetry", health_html)
        self.assertNotIn("Raw Health Endpoint Response", health_html)

        # #43: OperationsConsumer telemetry snapshot reads 'users_signin_today'
        from asgiref.sync import async_to_sync
        consumer = OperationsConsumer()
        with patch("campus.telemetry.get_traffic_telemetry", return_value={"users_signin_today": 17, "requests_today": 99}):
            snap = async_to_sync(consumer._get_telemetry_snapshot)()
        self.assertEqual(snap["signins_today"], 17)

        # #46: No modal divs nested inside <tbody> in operations_dashboard.html
        ops_tpl = (settings.BASE_DIR / "templates" / "nexus" / "operations_dashboard.html").read_text(encoding="utf-8")
        for tbody_block in re.findall(r"<tbody[^>]*>.*?</tbody>", ops_tpl, re.S):
            self.assertNotIn('class="modal fade"', tbody_block)

        # #38 & #60: Learn More policy accuracy
        single_session = LEARN_MORE_TOPICS["single-session"]
        self.assertIn("operating system", single_session["how_it_works_technical"].lower())
        self.assertNotIn("Web Browser, Standalone Desktop PWA", single_session["how_it_works_technical"])
        self.assertNotIn("Main Gate Desk", " ".join(LEARN_MORE_TOPICS["otp-delay"]["steps_to_resolve"]))
        self.assertIn("30 minutes", LEARN_MORE_TOPICS["profile-security"]["how_it_works_technical"])

        # #77 & #78: IndexNow key file + unique 80-160 char meta descriptions across public routes
        key = getattr(settings, "INDEXNOW_KEY", "")
        if key:
            idx_res = self.client.get(f"/{key}.txt")
            self.assertEqual(idx_res.status_code, 200)
            self.assertEqual(idx_res.content.decode("utf-8").strip(), key)

        public_paths = [
            "/", "/about/", "/coordinate/", "/accommodate/",
            "/services/", "/contributors/", "/feedback/", "/contact/",
        ] + [f"/learn-more/{slug}/" for slug in LEARN_MORE_TOPICS]
        seen = set()
        for path in public_paths:
            resp = self.client.get(path, secure=True)
            self.assertEqual(resp.status_code, 200, msg=f"{path} failed")
            html = resp.content.decode("utf-8")
            m = re.search(r'<meta\s+name="description"\s+content="([^"]*)"', html)
            self.assertIsNotNone(m, msg=f"Missing meta description on {path}")
            desc = m.group(1)
            self.assertGreaterEqual(len(desc), 80, msg=f"Description too short on {path}: {len(desc)}")
            self.assertLessEqual(len(desc), 160, msg=f"Description too long on {path}: {len(desc)}")
            self.assertNotIn(desc, seen, msg=f"Duplicate meta description on {path}")
            seen.add(desc)
