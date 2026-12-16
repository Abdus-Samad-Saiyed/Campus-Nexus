"""Tests for PERPETUATE curriculum schema, alias governance, and seeder idempotency."""

from io import StringIO

from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import RequestFactory, TestCase

from perpetuate.admin import SubjectAliasAdmin
from perpetuate.management.commands.seed_curriculum import seed_curriculum_data
from perpetuate.models import (
    CourseOffering,
    Subject,
    SubjectAlias,
    normalize_alias_key,
    normalize_course_code,
)
from perpetuate.scheme_data import ALL_BRANCHES, YEAR1_GROUP_A_BRANCHES, YEAR1_GROUP_B_BRANCHES


User = get_user_model()


class CurriculumSchemaTests(TestCase):
    def test_code_collision_allowed_with_different_titles(self):
        s1 = Subject.objects.create(
            code='hst-009',
            title='Philosophy for Engineers: Society, Culture and Ethics',
            offering_department='HST',
        )
        s2 = Subject.objects.create(
            code='HST009',
            title='Personal Financial Planning',
            offering_department='HST',
        )
        self.assertEqual(s1.code, 'HST009')
        self.assertEqual(s2.code, 'HST009')
        self.assertNotEqual(s1.slug, s2.slug)

    def test_duplicate_code_and_normalized_title_rejected(self):
        Subject.objects.create(code='CST306', title='Design & Analysis of Algorithms')
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Subject.objects.create(code='cst-306', title='  Design  &   Analysis   of Algorithms ')

    def test_alias_uniqueness_rejects_overlap_across_subjects(self):
        cse_daa = Subject.objects.create(code='CST306', title='Design & Analysis of Algorithms')
        ite_daa = Subject.objects.create(code='ITT301', title='Design and Analysis of Algorithms')

        a1 = SubjectAlias.objects.create(subject=cse_daa, alias='D.A.A.')
        self.assertEqual(a1.alias_normalized, 'DAA')
        self.assertEqual(normalize_alias_key('daa'), 'DAA')

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                SubjectAlias.objects.create(subject=ite_daa, alias='daa')

    def test_course_offering_study_year_derivation_and_uniqueness(self):
        subj = Subject.objects.create(code='CST201', title='Object Oriented Programming')
        off_sem3 = CourseOffering.objects.create(subject=subj, branch='CSE', semester=3)
        self.assertEqual(off_sem3.study_year, 2)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                CourseOffering.objects.create(subject=subj, branch='CSE', semester=3)

        elec = Subject.objects.create(
            code='MATEL01',
            title='Applied Statistics',
            course_kind='OPEN_ELECTIVE',
            is_elective=True,
        )
        off_elec = CourseOffering.objects.create(subject=elec, branch='ALL', semester=None, offering_role='OPEN_ELECTIVE')
        self.assertIsNone(off_elec.study_year)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                CourseOffering.objects.create(subject=elec, branch='ALL', semester=None)

    def test_admin_alias_approval_and_rejection_actions(self):
        staff = User.objects.create_user(
            username='admin_reviewer',
            email='admin@nitsri.ac.in',
            password='pass',
            enrollment_number='2024BCSE001',
            is_staff=True,
        )
        subj = Subject.objects.create(code='CST203', title='Database Management Systems')
        pending_alias = SubjectAlias.objects.create(subject=subj, alias='DBSys', status='PENDING')

        model_admin = SubjectAliasAdmin(SubjectAlias, AdminSite())
        request = RequestFactory().post('/admin/')
        request.user = staff

        model_admin.approve_aliases(request, SubjectAlias.objects.filter(pk=pending_alias.pk))
        pending_alias.refresh_from_db()
        self.assertEqual(pending_alias.status, 'APPROVED')
        self.assertEqual(pending_alias.reviewed_by, staff)
        self.assertIsNotNone(pending_alias.reviewed_at)

        model_admin.reject_aliases(request, SubjectAlias.objects.filter(pk=pending_alias.pk))
        pending_alias.refresh_from_db()
        self.assertEqual(pending_alias.status, 'REJECTED')


class SeedCurriculumCommandTests(TestCase):
    def test_seed_curriculum_populates_all_branches_semesters_electives_and_aliases(self):
        out = StringIO()
        call_command('seed_curriculum', stdout=out)
        self.assertIn('PERPETUATE curriculum seeded', out.getvalue())

        # Every branch x every semester (1..8) must have core/lab/project offerings
        for branch in ALL_BRANCHES:
            for semester in range(1, 9):
                self.assertTrue(
                    CourseOffering.objects.filter(branch=branch, semester=semester).exists(),
                    f'Missing offerings for {branch} Sem {semester}',
                )

        # Year 1 Group A vs Group B rotation checks
        for branch in YEAR1_GROUP_A_BRANCHES:
            self.assertTrue(
                CourseOffering.objects.filter(branch=branch, semester=1, subject__code='EET101').exists()
            )
            self.assertTrue(
                CourseOffering.objects.filter(branch=branch, semester=2, subject__code='MET101').exists()
            )
        for branch in YEAR1_GROUP_B_BRANCHES:
            self.assertTrue(
                CourseOffering.objects.filter(branch=branch, semester=1, subject__code='MET101').exists()
            )
            self.assertTrue(
                CourseOffering.objects.filter(branch=branch, semester=2, subject__code='EET101').exists()
            )

        # Code collisions both present cleanly
        self.assertEqual(Subject.objects.filter(code=normalize_course_code('HST009')).count(), 2)
        self.assertEqual(Subject.objects.filter(code=normalize_course_code('MAT201')).count(), 2)

        # Electives are strictly unbound from Semester / Year
        elective_offerings = CourseOffering.objects.filter(subject__is_elective=True)
        self.assertGreater(elective_offerings.count(), 100)
        self.assertFalse(elective_offerings.filter(semester__isnull=False).exists())
        self.assertFalse(elective_offerings.filter(study_year__isnull=False).exists())

        # Curated extra elective & fallback bucket exist
        self.assertTrue(Subject.objects.filter(code='MATEL01', title='Applied Statistics', is_elective=True).exists())
        self.assertTrue(Subject.objects.filter(code='MISC', course_kind='MISC', is_elective=False).exists())

        # Canonical aliases resolve cleanly
        daa_alias = SubjectAlias.objects.get(alias_normalized='DAA')
        self.assertEqual(daa_alias.subject.code, 'CST306')
        self.assertEqual(daa_alias.status, 'APPROVED')

    def test_seed_curriculum_is_idempotent(self):
        first = seed_curriculum_data()
        self.assertGreater(first['subjects_created'], 500)
        second = seed_curriculum_data()
        self.assertEqual(second['subjects_created'], 0)
        self.assertEqual(second['subjects_updated'], 0)
        self.assertEqual(second['offerings_created'], 0)
        self.assertEqual(second['offerings_updated'], 0)
        self.assertEqual(second['aliases_created'], 0)
        self.assertEqual(second['total_subjects'], first['total_subjects'])
        self.assertEqual(second['total_offerings'], first['total_offerings'])
        self.assertEqual(second['total_aliases'], first['total_aliases'])


import io
import shutil
import tempfile
import zipfile

from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from accounts.demo import ensure_guest_demo_user
from perpetuate.management.commands.seed_lore_archive import seed_lore_data
from perpetuate.models import (
    ResourceAttachment,
    ResourceContribution,
    ResourceLike,
    ResourceReport,
    StoredFile,
    StudyList,
)
from perpetuate.services.catalog_service import (
    get_batch_footprint_summary,
    get_trailblazers_leaderboard,
)
from perpetuate.services.upload_service import (
    PERPETUATE_MAX_FILE_BYTES,
    attach_validated_files_to_resource,
    validate_perpetuate_file,
    validate_perpetuate_file_batch,
)


def _make_png_upload(name: str = 'notes.png', color: tuple = (20, 180, 90)) -> SimpleUploadedFile:
    buf = io.BytesIO()
    Image.new('RGB', (80, 100), color=color).save(buf, format='PNG')
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/png')


def _make_pdf_upload(name: str = 'paper.pdf') -> SimpleUploadedFile:
    return SimpleUploadedFile(name, b'%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF', content_type='application/pdf')


def _make_txt_upload(name: str = 'readme.txt', content: bytes = b'NIT Srinagar notes syllabus overview') -> SimpleUploadedFile:
    return SimpleUploadedFile(name, content, content_type='text/plain')


def _make_zip_upload(name: str = 'bundle.zip') -> SimpleUploadedFile:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as zf:
        zf.writestr('syllabus.txt', 'Unit 1 Dynamic Programming & Greedy Algorithms')
    return SimpleUploadedFile(name, buf.getvalue(), content_type='application/zip')


class PerpetuateAccessControlTests(TestCase):
    databases = {'default', 'guest_demo'}

    def setUp(self):
        self.media_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media_dir, True)
        seed_curriculum_data()
        ensure_guest_demo_user('default')
        ensure_guest_demo_user('guest_demo')

        self.verified_student = User.objects.create_user(
            username='2024BCSE065',
            enrollment_number='2024BCSE065',
            email='verified@nitsri.ac.in',
            password='Password@123',
            phone_number='9876500001',
            first_name='Abdus',
            last_name='Samad',
            verified=True,
        )
        self.unverified_student = User.objects.create_user(
            username='2025BCSE010',
            enrollment_number='2025BCSE010',
            email='unverified@nitsri.ac.in',
            password='Password@123',
            phone_number='9876500002',
            first_name='Aarav',
            last_name='Verma',
            verified=False,
        )
        self.subject = Subject.objects.get(code='CST306', title='Design & Analysis of Algorithms')

        self.resources = []
        for idx in range(1, 16):
            r = ResourceContribution.objects.create(
                title=f'DAA Resource #{idx}',
                contribution_type='PYQ',
                exam_type='MIDSEM',
                subject=self.subject,
                branch='CSE',
                semester=5,
                contributor=self.verified_student,
                likes_count=idx * 3,
                is_public_sample=idx >= 6,
                external_gdrive_url=f'https://drive.google.com/file/d/sample{idx}/view',
            )
            self.resources.append(r)

    def test_vote_reconciliation_preserves_rows(self):
        from importlib import import_module
        from types import SimpleNamespace
        from django.apps import apps
        from django.db import connection

        resource = self.resources[-1]
        vote = ResourceLike.objects.create(resource=resource, user=self.verified_student)
        migration = import_module('perpetuate.migrations.0004_reconcile_votes_and_public_samples')
        self.assertGreater(resource.likes_count, 1)
        migration.reconcile_archive(apps, SimpleNamespace(connection=connection))
        resource.refresh_from_db()
        self.assertEqual(resource.likes_count, 1)
        self.assertTrue(ResourceLike.objects.filter(pk=vote.pk).exists())
        self.assertFalse(ResourceContribution.objects.filter(likes_count__gt=1).exists())

    def test_signed_in_exports_and_original_bytes(self):
        from pypdf import PdfReader, PdfWriter

        paper = self.resources[-1]
        with override_settings(MEDIA_ROOT=self.media_dir):
            upload = _make_png_upload()
            original = upload.read()
            upload.seek(0)
            attach_validated_files_to_resource(resource=paper, validated_files=[(upload, 'png')])
            attachment = paper.attachments.get()
            writer = PdfWriter()
            writer.add_blank_page(400, 500)
            source_pdf = io.BytesIO()
            writer.write(source_pdf)
            pdf_upload = SimpleUploadedFile('paper.pdf', source_pdf.getvalue(), content_type='application/pdf')
            attach_validated_files_to_resource(resource=paper, validated_files=[(pdf_upload, 'pdf')])
            pdf_attachment = paper.attachments.exclude(pk=attachment.pk).get()
            sample = self.client.get(reverse('perpetuate:preview_attachment', args=[pdf_attachment.pk]))
            self.assertEqual(sample.status_code, 200)
            with Image.open(io.BytesIO(b''.join(sample.streaming_content))) as rendered:
                self.assertEqual(rendered.format, 'WEBP')
                self.assertEqual(rendered.size, (800, 1000))

            endpoint = reverse('perpetuate:export_resources')
            data = {'resources': [str(paper.pk)], 'format': 'zip'}
            self.assertEqual(self.client.post(endpoint, data).status_code, 302)
            self.client.force_login(self.verified_student)
            response = self.client.post(endpoint, data)
            try:
                self.assertEqual(response.status_code, 200)
                with zipfile.ZipFile(io.BytesIO(b''.join(response.streaming_content))) as archive:
                    self.assertEqual(archive.read(archive.namelist()[0]), original)
            finally:
                if not response.closed:
                    response.close()
            data['format'] = 'pdf'
            response = self.client.post(endpoint, data)
            try:
                self.assertEqual(response.status_code, 200)
                reader = PdfReader(io.BytesIO(b''.join(response.streaming_content)))
                self.assertEqual(len(reader.pages), 2)
                self.assertEqual(reader.pages[0].images[0].image.getpixel((0, 0)), (20, 180, 90))
            finally:
                if not response.closed:
                    response.close()
            data['format'] = 'individual'
            self.assertContains(self.client.post(endpoint, data), reverse(
                'perpetuate:download_attachment', args=[attachment.pk],
            ))

    def test_logged_out_and_guest_demo_only_see_curated_samples(self):
        # Anonymous visitor sees exactly Top 10 sorted by likes_count desc
        resp = self.client.get(reverse('perpetuate:archive_index'))
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.context['has_full_access'])
        self.assertEqual(len(resp.context['resources']), 10)
        self.assertEqual(resp.context['resources'][0], self.resources[5])
        self.assertEqual(resp.context['resources'][-1], self.resources[-1])

        # Attempting search/filter query params stays locked on Top 10
        resp_filtered = self.client.get(reverse('perpetuate:archive_index') + '?q=DAA&page=2')
        self.assertEqual(resp_filtered.status_code, 200)
        self.assertFalse(resp_filtered.context['has_full_access'])
        self.assertTrue(resp_filtered.context['attempted_unlock'])
        self.assertEqual(len(resp_filtered.context['resources']), 10)

        # Guest Demo is restricted to Top 10: CAN view Top-10 papers inline, blocked from #11+ & offline downloads
        self.client.get(reverse('enter_guest_demo'))
        demo_index = self.client.get(reverse('perpetuate:archive_index'))
        self.assertEqual(demo_index.status_code, 200)
        self.assertFalse(demo_index.context['has_full_access'])
        self.assertTrue(demo_index.context['is_demo_visitor'])
        self.assertEqual(len(demo_index.context['resources']), 10)

        top_paper = self.resources[-1]      # likes_count=45 (#1 most liked)
        outside_paper = self.resources[0]   # likes_count=3 (#15, outside Top 10)

        with override_settings(MEDIA_ROOT=self.media_dir):
            ok, err, validated = validate_perpetuate_file_batch([_make_png_upload('top10.png')])
            self.assertTrue(ok, err)
            attach_validated_files_to_resource(resource=top_paper, validated_files=validated)
            top_att = top_paper.attachments.first()

            ok2, err2, validated2 = validate_perpetuate_file_batch([_make_png_upload('outside15.png', color=(90, 40, 200))])
            self.assertTrue(ok2, err2)
            attach_validated_files_to_resource(resource=outside_paper, validated_files=validated2)
            outside_att = outside_paper.attachments.first()

            # Top 10 paper detail + inline attachment view are unlocked for Guest Demo
            top_detail = self.client.get(reverse('perpetuate:resource_detail', args=[top_paper.id]))
            self.assertEqual(top_detail.status_code, 200)
            self.assertFalse(top_detail.context['has_full_access'])
            self.assertContains(top_detail, 'Student Account Required')

            inline_resp = self.client.get(reverse('perpetuate:download_attachment', args=[top_att.id]) + '?inline=1')
            self.assertEqual(inline_resp.status_code, 302)
            self.assertNotContains(top_detail, top_paper.external_gdrive_url)
            preview = self.client.get(reverse('perpetuate:preview_attachment', args=[top_att.id]))
            self.assertEqual(preview.status_code, 200)
            self.assertEqual(preview['Content-Type'], 'image/webp')
            with Image.open(io.BytesIO(b''.join(preview.streaming_content))) as image:
                self.assertEqual(image.format, 'WEBP')
            hidden = self.client.get(reverse('perpetuate:preview_attachment', args=[outside_att.id]))
            self.assertEqual(hidden.status_code, 404)

            # Offline download (no inline=1) and outside-Top-10 papers route to dedicated unlock gate
            dl_blocked = self.client.get(reverse('perpetuate:download_attachment', args=[top_att.id]))
            self.assertEqual(dl_blocked.status_code, 302)
            self.assertIn('/perpetuate/unlock/', dl_blocked['Location'])

            out_detail = self.client.get(reverse('perpetuate:resource_detail', args=[outside_paper.id]))
            self.assertEqual(out_detail.status_code, 302)
            self.assertIn('/perpetuate/unlock/', out_detail['Location'])

            out_inline = self.client.get(reverse('perpetuate:download_attachment', args=[outside_att.id]) + '?inline=1')
            self.assertEqual(out_inline.status_code, 302)
            self.assertIn('/perpetuate/unlock/', out_inline['Location'])

        # Upload, Study Lists, and Aliases pages open cleanly with explicit Lock UI (never bounce to dashboard)
        for url in (
            reverse('perpetuate:contribute'),
            reverse('perpetuate:study_lists'),
            reverse('perpetuate:propose_alias'),
        ):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200)
            self.assertFalse(r.context['has_full_access'])
            self.assertContains(r, 'Student Account Required')

        # Mutations & locked actions route cleanly to dedicated unlock gate
        for post_url in (
            reverse('perpetuate:contribute'),
            reverse('perpetuate:create_study_list'),
            reverse('perpetuate:propose_alias'),
            reverse('perpetuate:toggle_like', args=[top_paper.id]),
            reverse('perpetuate:toggle_list_item', args=[top_paper.id]),
            reverse('perpetuate:report_resource', args=[top_paper.id]),
        ):
            pr = self.client.post(post_url, data={})
            self.assertEqual(pr.status_code, 302)
            self.assertIn('/perpetuate/unlock/', pr['Location'])

        gate = self.client.get(reverse('perpetuate:unlock_access') + '?feature=contribute')
        self.assertEqual(gate.status_code, 200)
        self.assertContains(gate, 'Create Student Account')
        self.assertContains(gate, reverse('perpetuate:unlock_signin'))

        # Clicking Sign In from Guest Demo logs out GUEST_DEMO and opens /login/ instead of bouncing to /dashboard/
        signin_redirect = self.client.get(reverse('perpetuate:unlock_signin') + '?next=/perpetuate/contribute/')
        self.assertEqual(signin_redirect.status_code, 302)
        self.assertIn('/login/', signin_redirect['Location'])
        login_page = self.client.get(signin_redirect['Location'])
        self.assertEqual(login_page.status_code, 200)

    def test_verified_and_unverified_students_have_full_read_search_and_contribute_access(self):
        for user in (self.verified_student, self.unverified_student):
            self.client.force_login(user)
            idx_resp = self.client.get(reverse('perpetuate:archive_index') + '?q=DAA')
            self.assertEqual(idx_resp.status_code, 200)
            self.assertTrue(idx_resp.context['has_full_access'])
            self.assertEqual(idx_resp.context['page_obj'].paginator.count, 15)

            detail_resp = self.client.get(reverse('perpetuate:resource_detail', args=[self.resources[0].id]))
            self.assertEqual(detail_resp.status_code, 200)

            contrib_resp = self.client.get(reverse('perpetuate:contribute'))
            self.assertEqual(contrib_resp.status_code, 200)


class PerpetuateUploadAndDedupeTests(TestCase):
    def setUp(self):
        self.media_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media_dir, True)
        seed_curriculum_data()
        self.student = User.objects.create_user(
            username='2024BCSE077',
            enrollment_number='2024BCSE077',
            email='uploader@nitsri.ac.in',
            password='Password@123',
            phone_number='9876500003',
            branch='CSE',
            verified=False,
        )
        self.subject = Subject.objects.get(code='CST253', title='Theory of Computation')

    def test_multi_file_upload_standardizes_names_and_deduplicates_sha256(self):
        with override_settings(MEDIA_ROOT=self.media_dir):
            self.client.force_login(self.student)
            img1 = _make_png_upload('raw scan 1.png', color=(10, 90, 200))
            pdf1 = _make_pdf_upload('rough.pdf')
            txt1 = _make_txt_upload('summary.txt')
            zip1 = _make_zip_upload('archive.zip')

            resp = self.client.post(
                reverse('perpetuate:contribute'),
                data={
                    'title': '4th Sem CSE TOC Complete Bundle',
                    'contribution_type': 'PYQ',
                    'exam_type': 'MIDSEM',
                    'academic_year_label': '2025',
                    'scope_category': 'CORE',
                    'branch': 'CSE',
                    'semester': '4',
                    'subject': str(self.subject.id),
                    'description': 'Multi-format validated bundle',
                    'attachments': [img1, pdf1, txt1, zip1],
                },
            )
            self.assertEqual(resp.status_code, 302)
            r1 = ResourceContribution.objects.get(title='4th Sem CSE TOC Complete Bundle')
            atts = list(r1.attachments.all())
            self.assertEqual(len(atts), 4)
            self.assertTrue(atts[0].standardized_filename.startswith('4th-Sem-CSE_MidSem_CST253_'))
            self.assertTrue(atts[0].standardized_filename.endswith('_p01.png'))
            self.assertEqual(StoredFile.objects.count(), 4)

            # Second submission uploading the exact same PNG content must reuse StoredFile via SHA-256
            dup_img = _make_png_upload('duplicate_copy.png', color=(10, 90, 200))
            resp2 = self.client.post(
                reverse('perpetuate:contribute'),
                data={
                    'title': 'Duplicate TOC Scan Test',
                    'contribution_type': 'NOTES',
                    'exam_type': 'OTHER',
                    'scope_category': 'CORE',
                    'branch': 'CSE',
                    'semester': '4',
                    'subject': str(self.subject.id),
                    'attachments': [dup_img],
                },
            )
            self.assertEqual(resp2.status_code, 302)
            self.assertEqual(StoredFile.objects.count(), 4)
            r2 = ResourceContribution.objects.get(title='Duplicate TOC Scan Test')
            att2 = r2.attachments.first()
            self.assertEqual(att2.stored_file_id, atts[0].stored_file_id)
            att2.stored_file.refresh_from_db()
            self.assertEqual(att2.stored_file.dedupe_hits, 1)

            # Authenticated download works and serves standardized filename
            dl = self.client.get(reverse('perpetuate:download_attachment', args=[att2.id]))
            self.assertEqual(dl.status_code, 200)
            self.assertIn(att2.standardized_filename, dl['Content-Disposition'])
            _ = b''.join(dl.streaming_content)
            if getattr(dl, 'file_to_stream', None):
                dl.file_to_stream.close()

    def test_upload_rejects_disguised_files_bad_gdrive_urls_and_over_100mb(self):
        with override_settings(MEDIA_ROOT=self.media_dir):
            self.client.force_login(self.student)

            # Disguised ZIP renamed to .txt
            fake_txt = SimpleUploadedFile('malware.txt', b'PK\x03\x04not_real_text', content_type='text/plain')
            resp_fake = self.client.post(
                reverse('perpetuate:contribute'),
                data={
                    'title': 'Disguised File',
                    'contribution_type': 'NOTES',
                    'exam_type': 'OTHER',
                    'scope_category': 'CORE',
                    'branch': 'CSE',
                    'semester': '4',
                    'subject': str(self.subject.id),
                    'attachments': [fake_txt],
                },
            )
            self.assertEqual(resp_fake.status_code, 200)
            self.assertFalse(ResourceContribution.objects.filter(title='Disguised File').exists())

            # Bad external URL (non-Google Drive host)
            resp_bad_url = self.client.post(
                reverse('perpetuate:contribute'),
                data={
                    'title': 'Bad Drive Host',
                    'contribution_type': 'NOTES',
                    'exam_type': 'OTHER',
                    'scope_category': 'CORE',
                    'branch': 'CSE',
                    'semester': '4',
                    'subject': str(self.subject.id),
                    'external_gdrive_url': 'https://evil.example.com/file.zip',
                },
            )
            self.assertEqual(resp_bad_url.status_code, 200)
            self.assertFalse(ResourceContribution.objects.filter(title='Bad Drive Host').exists())

            # Valid Google Drive link without files succeeds
            resp_ok_url = self.client.post(
                reverse('perpetuate:contribute'),
                data={
                    'title': 'Huge Lecture Video Bundle Drive Link',
                    'contribution_type': 'REFERENCE',
                    'exam_type': 'OTHER',
                    'scope_category': 'CORE',
                    'branch': 'CSE',
                    'semester': '4',
                    'subject': str(self.subject.id),
                    'external_gdrive_url': 'https://drive.google.com/file/d/abc123XYZ/view',
                },
            )
            self.assertEqual(resp_ok_url.status_code, 302)
            self.assertTrue(ResourceContribution.objects.filter(title='Huge Lecture Video Bundle Drive Link').exists())

        # Direct validator check for >100 MB cap
        class _FakeOversizedFile:
            name = 'huge_notes.pdf'
            size = PERPETUATE_MAX_FILE_BYTES + 1
            def tell(self): return 0
            def seek(self, *a): pass
            def read(self, n=-1): return b'%PDF-1.4'

        ok, err, _ = validate_perpetuate_file(_FakeOversizedFile())
        self.assertFalse(ok)
        self.assertIn('100 MB', err)


class PerpetuateDiscoveryModerationAndLoreTests(TestCase):
    def setUp(self):
        self.media_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media_dir, True)
        seed_curriculum_data()
        self.staff = User.objects.create_user(
            username='2022BCSE001',
            enrollment_number='2022BCSE001',
            email='staff@nitsri.ac.in',
            password='Password@123',
            phone_number='9876500004',
            is_staff=True,
            verified=True,
        )
        self.senior = User.objects.create_user(
            username='2023BCSE015',
            enrollment_number='2023BCSE015',
            email='senior@nitsri.ac.in',
            password='Password@123',
            phone_number='9876500005',
            first_name='Rohan',
            last_name='Koul',
            branch='CSE',
            verified=True,
        )
        self.daa = Subject.objects.get(code='CST306', title='Design & Analysis of Algorithms')
        self.misc_subj = Subject.objects.get(course_kind='MISC')

    def test_alias_search_study_lists_likes_leaderboard_and_moderation(self):
        self.client.force_login(self.senior)

        # Named upload + Anonymous upload by 2023 batch
        named_res = ResourceContribution.objects.create(
            title='DAA Midsem Official Paper',
            contribution_type='PYQ',
            exam_type='MIDSEM',
            subject=self.daa,
            branch='CSE',
            semester=5,
            contributor=self.senior,
            is_anonymous=False,
            external_gdrive_url='https://drive.google.com/file/d/named1/view',
        )
        anon_res = ResourceContribution.objects.create(
            title='Confidential Extra Practice (Misc)',
            contribution_type='EXTRA',
            exam_type='OTHER',
            subject=self.misc_subj,
            branch='CSE',
            contributor=self.senior,
            is_anonymous=True,
            is_miscellaneous=True,
            external_gdrive_url='https://drive.google.com/file/d/anon1/view',
        )

        # Alias search ('DAA') finds named_res immediately
        alias_resp = self.client.get(reverse('perpetuate:archive_index') + '?q=DAA')
        self.assertContains(alias_resp, 'DAA Midsem Official Paper')

        # Overlapping alias proposal fails cleanly
        overlap = self.client.post(
            reverse('perpetuate:propose_alias'),
            data={'subject': str(self.misc_subj.id), 'alias': 'd.a.a.'},
        )
        # Note MISC isn't in AliasProposalForm queryset; pick another canonical subject
        dbms = Subject.objects.get(code='CST203', title='Database Management Systems')
        overlap2 = self.client.post(
            reverse('perpetuate:propose_alias'),
            data={'subject': str(dbms.id), 'alias': 'd.a.a.'},
        )
        self.assertEqual(overlap2.status_code, 200)
        self.assertContains(overlap2, 'overlaps with an existing alias')

        # Like toggle updates likes_count transactionally
        like_resp = self.client.post(reverse('perpetuate:toggle_like', args=[named_res.id]))
        self.assertEqual(like_resp.status_code, 302)
        named_res.refresh_from_db()
        self.assertEqual(named_res.likes_count, 1)

        # Study lists (Starred + custom)
        self.client.post(
            reverse('perpetuate:toggle_list_item', args=[named_res.id]),
            data={'system_kind': 'STARRED'},
        )
        self.client.post(reverse('perpetuate:create_study_list'), data={'name': '5th Sem Exam Sprint'})
        custom_list = StudyList.objects.get(owner=self.senior, name='5th Sem Exam Sprint')
        self.client.post(
            reverse('perpetuate:toggle_list_item', args=[named_res.id]),
            data={'list_id': str(custom_list.id)},
        )
        self.assertEqual(custom_list.items.count(), 1)

        # Trailblazers excludes anonymous submission, whereas batch tally counts BOTH (total=2, anon=1)
        leaders = get_trailblazers_leaderboard()
        self.assertEqual(len(leaders), 1)
        self.assertEqual(leaders[0]['enrollment_number'], '2023BCSE015')
        self.assertEqual(leaders[0]['total_uploads'], 1)

        batches = get_batch_footprint_summary()
        batch_2023 = next(b for b in batches if b['contributor_joining_year'] == 2023)
        self.assertEqual(batch_2023['total_uploads'], 2)
        self.assertEqual(batch_2023['anonymous_uploads'], 1)

        # Student reports anon_res -> Admin re-categorizes Misc -> Then takes down via report
        self.client.post(
            reverse('perpetuate:report_resource', args=[anon_res.id]),
            data={'reason': 'INAPPROPRIATE', 'details': 'Off-topic content'},
        )
        rep = ResourceReport.objects.get(resource=anon_res, reporter=self.senior)
        self.assertEqual(rep.status, 'OPEN')

        self.client.force_login(self.staff)
        self.client.post(
            reverse('perpetuate:moderation_action'),
            data={
                'action': 'recategorize_misc',
                'resource_id': str(anon_res.id),
                'subject': str(self.daa.id),
                'branch': 'CSE',
                'semester': '5',
            },
        )
        anon_res.refresh_from_db()
        self.assertFalse(anon_res.is_miscellaneous)
        self.assertEqual(anon_res.subject_id, self.daa.id)

        self.client.post(
            reverse('perpetuate:moderation_action'),
            data={'action': 'takedown_resource', 'report_id': str(rep.id), 'resolution_note': 'Removed'},
        )
        anon_res.refresh_from_db()
        self.assertEqual(anon_res.status, 'REMOVED')

        self.client.force_login(self.senior)
        self.assertEqual(self.client.get(reverse('perpetuate:resource_detail', args=[anon_res.id])).status_code, 404)

    def test_seed_lore_archive_imports_all_34_pngs_idempotently(self):
        with override_settings(MEDIA_ROOT=self.media_dir):
            first = seed_lore_data()
            self.assertEqual(first['resources_created'], 20)
            self.assertEqual(first['attachments_created'], 34)
            self.assertEqual(ResourceAttachment.objects.count(), 34)

            # All seeded LORE items belong exclusively to Abdus Samad Saiyed (2024BCSE065)
            lore_qs = ResourceContribution.objects.all()
            self.assertEqual(lore_qs.count(), 20)
            self.assertEqual(
                lore_qs.filter(
                    contributor__enrollment_number='2024BCSE065',
                    contributor_joining_year=2024,
                    is_anonymous=False,
                ).count(),
                20,
            )
            author = User.objects.get(enrollment_number='2024BCSE065')
            self.assertEqual(author.first_name, 'Abdus')
            self.assertEqual(author.last_name, 'Samad Saiyed')

            # Simulate an older DB where one LORE row was attributed to another student & anonymous
            sample = lore_qs.first()
            sample.contributor = self.senior
            sample.contributor_joining_year = 2023
            sample.is_anonymous = True
            sample.save(update_fields=['contributor', 'contributor_joining_year', 'is_anonymous'])

            second = seed_lore_data()
            self.assertEqual(second['resources_created'], 0)
            self.assertEqual(second['skipped_existing'], 20)
            self.assertEqual(second['reattributed'], 1)
            sample.refresh_from_db()
            self.assertEqual(sample.contributor_id, author.id)
            self.assertEqual(sample.contributor_joining_year, 2024)
            self.assertFalse(sample.is_anonymous)
            self.assertEqual(ResourceAttachment.objects.count(), 34)

            leaders = get_trailblazers_leaderboard()
            self.assertEqual(leaders[0]['enrollment_number'], '2024BCSE065')
            self.assertEqual(leaders[0]['display_name'], 'Abdus Samad Saiyed')
            self.assertEqual(leaders[0]['total_uploads'], 20)

    def test_pages_and_media_protection_render_cleanly(self):
        with override_settings(MEDIA_ROOT=self.media_dir):
            self.client.force_login(self.senior)
            img = _make_png_upload('scan.png')
            self.client.post(
                reverse('perpetuate:contribute'),
                data={
                    'title': 'Media Guard Test Scan',
                    'contribution_type': 'NOTES',
                    'exam_type': 'OTHER',
                    'scope_category': 'CORE',
                    'branch': 'CSE',
                    'semester': '5',
                    'subject': str(self.daa.id),
                    'attachments': [img],
                },
            )
            att = ResourceAttachment.objects.get(resource__title='Media Guard Test Scan')
            for url in (
                reverse('perpetuate:trailblazers'),
                reverse('perpetuate:study_lists'),
                reverse('perpetuate:propose_alias'),
                reverse('service_catalogue'),
            ):
                self.assertEqual(self.client.get(url).status_code, 200)

            self.client.force_login(self.staff)
            self.assertEqual(self.client.get(reverse('perpetuate:moderation')).status_code, 200)

            # Logged-out visitor blocked from raw /media/perpetuate_files/...
            self.client.logout()
            raw_media_url = f"/media/{att.stored_file.file.name}"
            self.assertIn(self.client.get(raw_media_url).status_code, (302, 403))
            self.assertEqual(self.client.get(reverse('perpetuate:trailblazers')).status_code, 200)

