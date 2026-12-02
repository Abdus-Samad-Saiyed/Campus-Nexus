"""
Idempotent extensive demo data seeder for Campus Nexus (PostgreSQL).

Creates:
1. Matrix cohort: 5 years (2024-2028) x 8 branches (CSE, ITE, ECE, MEC, ELE, CIV, MME, CHE)
   x 2 genders (M, F) x 3 Bachelors ('B') students per combination = 240 users.
2. Dedicated test & debug pair accounts (2 of each kind):
   - 2 Male Admins (20XXBCSE001, 20XXBECE002)
   - 2 Female Admins (20XXBCSE003, 20XXBITE004)
   - 2 Male Non-Admin Students (20XXBECE005, 20XXBMEC006)
   - 2 Female Non-Admin Students (20XXBMME007, 20XXBCHE008)
   Plus 2 unverified M/F debug accounts (20XXBCIV009, 20XXBELE010) and GUEST_DEMO.
3. Rich sample data across Coordinate, Accommodate, Social/DMs, Notices, Verification Queue,
   and Platform Feedback, plus writes demo.md with login credentials.
"""

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand
from django.db import connection, transaction
from django.utils import timezone

from accounts.demo import ensure_guest_demo_user
from accounts.models import (
    AccountApplication,
    Announcement,
    Contributor,
    DirectMessage,
    Friendship,
    PhysicalVerificationRequest,
    PlatformFeedback,
    User,
)
from coordinate.models import (
    ParticipantStatus,
    RideMessage,
    RideParticipant,
    RideRequest,
    RideReview,
)


DEMO_PASSWORD = "DemoPass123!"

MATRIX_YEARS = (2024, 2025, 2026, 2027, 2028)
MATRIX_BRANCHES = ("CSE", "ITE", "ECE", "MEC", "ELE", "CIV", "MME", "CHE")
MATRIX_GENDERS = ("M", "F")
MATRIX_SLOTS_VERIFIED = (True, True, False)

_MALE_FIRST_NAMES = (
    "Aarav", "Vivaan", "Aditya", "Vihaan", "Arjun", "Sai", "Reyansh", "Ayaan",
    "Krishna", "Ishaan", "Shaurya", "Atharv", "Kabir", "Rohan", "Karan", "Dev",
)
_FEMALE_FIRST_NAMES = (
    "Aadhya", "Ananya", "Diya", "Pari", "Saanvi", "Aanya", "Navya", "Myra",
    "Zoya", "Meera", "Priya", "Neha", "Kavya", "Riya", "Ira", "Tara",
)
_LAST_NAMES = (
    "Sharma", "Verma", "Khan", "Patel", "Nair", "Bhat", "Joshi", "Kulkarni",
    "Malhotra", "Rathore", "Deshmukh", "Gupta", "Iyer", "Chopra", "Mehta", "Sen",
)

TEST_DEBUG_ACCOUNTS = [
    # --- Admin (Staff + Superuser) - Male (2) ---
    {
        "enrollment_number": "20XXBCSE001",
        "first_name": "Aarav",
        "last_name": "Sharma",
        "email": "admin.m1@campus.demo",
        "phone_number": "9000000001",
        "gender": "M",
        "verified": True,
        "is_staff": True,
        "is_superuser": True,
        "bio": "Admin Debug Account #1 (Male Superuser).",
        "category": "Admin (Male #1)",
    },
    {
        "enrollment_number": "20XXBECE002",
        "first_name": "Vikram",
        "last_name": "Rathore",
        "email": "admin.m2@campus.demo",
        "phone_number": "9000000002",
        "gender": "M",
        "verified": True,
        "is_staff": True,
        "is_superuser": True,
        "bio": "Admin Debug Account #2 (Male Superuser).",
        "category": "Admin (Male #2)",
    },
    # --- Admin (Staff + Superuser) - Female (2) ---
    {
        "enrollment_number": "20XXBCSE003",
        "first_name": "Zoya",
        "last_name": "Khan",
        "email": "admin.f1@campus.demo",
        "phone_number": "9000000003",
        "gender": "F",
        "verified": True,
        "is_staff": True,
        "is_superuser": True,
        "bio": "Admin Debug Account #1 (Female Superuser).",
        "category": "Admin (Female #1)",
    },
    {
        "enrollment_number": "20XXBITE004",
        "first_name": "Neha",
        "last_name": "Kulkarni",
        "email": "admin.f2@campus.demo",
        "phone_number": "9000000004",
        "gender": "F",
        "verified": True,
        "is_staff": True,
        "is_superuser": True,
        "bio": "Admin Debug Account #2 (Female Superuser).",
        "category": "Admin (Female #2)",
    },
    # --- Non-Admin Verified Student - Male (2) ---
    {
        "enrollment_number": "20XXBECE005",
        "first_name": "Kabir",
        "last_name": "Verma",
        "email": "student.m1@campus.demo",
        "phone_number": "9000000005",
        "gender": "M",
        "verified": True,
        "is_staff": False,
        "is_superuser": False,
        "bio": "Non-Admin Debug Account #1 (Verified Male Student).",
        "category": "Non-Admin Verified (Male #1)",
    },
    {
        "enrollment_number": "20XXBMEC006",
        "first_name": "Arjun",
        "last_name": "Malhotra",
        "email": "student.m2@campus.demo",
        "phone_number": "9000000006",
        "gender": "M",
        "verified": True,
        "is_staff": False,
        "is_superuser": False,
        "bio": "Non-Admin Debug Account #2 (Verified Male Student).",
        "category": "Non-Admin Verified (Male #2)",
    },
    # --- Non-Admin Verified Student - Female (2) ---
    {
        "enrollment_number": "20XXBMME007",
        "first_name": "Meera",
        "last_name": "Nair",
        "email": "student.f1@campus.demo",
        "phone_number": "9000000007",
        "gender": "F",
        "verified": True,
        "is_staff": False,
        "is_superuser": False,
        "bio": "Non-Admin Debug Account #1 (Verified Female Student).",
        "category": "Non-Admin Verified (Female #1)",
    },
    {
        "enrollment_number": "20XXBCHE008",
        "first_name": "Priya",
        "last_name": "Deshmukh",
        "email": "student.f2@campus.demo",
        "phone_number": "9000000008",
        "gender": "F",
        "verified": True,
        "is_staff": False,
        "is_superuser": False,
        "bio": "Non-Admin Debug Account #2 (Verified Female Student).",
        "category": "Non-Admin Verified (Female #2)",
    },
    # --- Non-Admin Unverified Student - Male & Female (2) ---
    {
        "enrollment_number": "20XXBCIV009",
        "first_name": "Rohan",
        "last_name": "Bhat",
        "email": "unverified.m@campus.demo",
        "phone_number": "9000000009",
        "gender": "M",
        "verified": False,
        "is_staff": False,
        "is_superuser": False,
        "bio": "Non-Admin Debug Account (Unverified Male Student).",
        "category": "Non-Admin Unverified (Male)",
    },
    {
        "enrollment_number": "20XXBELE010",
        "first_name": "Ananya",
        "last_name": "Joshi",
        "email": "unverified.f@campus.demo",
        "phone_number": "9000000010",
        "gender": "F",
        "verified": False,
        "is_staff": False,
        "is_superuser": False,
        "bio": "Non-Admin Debug Account (Unverified Female Student).",
        "category": "Non-Admin Unverified (Female)",
    },
]


def build_matrix_user_specs() -> list[dict]:
    """Generate 3 Bachelors ('B') users for every (year 2024-2028, branch, gender) combination = 240 specs."""
    specs = []
    phone_seq = 9100000000
    for y_idx, year in enumerate(MATRIX_YEARS):
        for b_idx, branch in enumerate(MATRIX_BRANCHES):
            for gender in MATRIX_GENDERS:
                roll_base = 801 if gender == "M" else 901
                first_pool = _MALE_FIRST_NAMES if gender == "M" else _FEMALE_FIRST_NAMES
                for slot_idx, is_verified in enumerate(MATRIX_SLOTS_VERIFIED):
                    roll = f"{roll_base + slot_idx:03d}"
                    enr = f"{year}B{branch}{roll}"
                    phone_seq += 1
                    fname = first_pool[(y_idx * 5 + b_idx * 3 + slot_idx) % len(first_pool)]
                    lname = _LAST_NAMES[(y_idx * 7 + b_idx * 2 + slot_idx + (1 if gender == "F" else 0)) % len(_LAST_NAMES)]
                    specs.append({
                        "enrollment_number": enr,
                        "first_name": fname,
                        "last_name": lname,
                        "email": f"{enr.lower()}@campus.demo",
                        "phone_number": str(phone_seq),
                        "branch": branch,
                        "degree": "Bachelors",
                        "joining_year": year,
                        "roll_number": roll,
                        "gender": gender,
                        "verified": is_verified,
                    })
    return specs


class Command(BaseCommand):
    help = "Seed extensive PostgreSQL demo matrix (240 cohort users), test/debug pair accounts, and demo.md."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Delete previously seeded demo data (20XX* and matrix cohort 801-903) before re-creating.",
        )
        parser.add_argument(
            "--port",
            type=int,
            default=8000,
            help="Localhost demo port recorded in demo.md (default: 8000).",
        )
        parser.add_argument(
            "--demo-md",
            type=str,
            default="",
            help="Optional output path for generated demo.md (defaults to BASE_DIR/demo.md).",
        )

    def handle(self, *args, **options):
        if options.get("reset"):
            self._reset_demo_records()

        hashed_pw = make_password(DEMO_PASSWORD)
        debug_users = self._seed_test_debug_users(hashed_pw)
        matrix_specs = build_matrix_user_specs()
        matrix_users = self._seed_matrix_users(matrix_specs, hashed_pw)

        self._seed_social_and_notices(debug_users, matrix_users)
        self._seed_verification_queue(debug_users, matrix_users)
        self._seed_coordinate_rides(debug_users, matrix_users)
        if connection.vendor == "postgresql":
            self._seed_accommodate_groups(debug_users, matrix_users)
        else:
            self.stdout.write(
                self.style.WARNING("[DEMO SEED] Non-PostgreSQL backend detected; skipping accommodate Range seed.")
            )
        self._seed_feedback(debug_users, matrix_users)

        try:
            from perpetuate.management.commands.seed_curriculum import seed_curriculum_data
            from perpetuate.management.commands.seed_lore_archive import seed_lore_data
            seed_curriculum_data(using="default")
            seed_lore_data(using="default")
        except Exception as exc:
            self.stdout.write(self.style.WARNING(f"[DEMO SEED] Perpetuate seed skipped: {exc}"))

        ensure_guest_demo_user("default")
        try:
            ensure_guest_demo_user("guest_demo")
        except Exception:
            pass

        demo_md_arg = options.get("demo_md") or ""
        demo_md_path = Path(demo_md_arg) if demo_md_arg else (Path(settings.BASE_DIR) / "demo.md")
        self._write_demo_md(demo_md_path, options.get("port", 8000), matrix_specs)

        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS(f"Extensive demo suite seeded ({len(TEST_DEBUG_ACCOUNTS)} test/debug + {len(matrix_specs)} matrix users)."))
        self.stdout.write(f"  Credentials & quickstart written to: {demo_md_path}")
        self.stdout.write(f"  Shared password for all seeded accounts: {DEMO_PASSWORD}")

    def _all_demo_enrollments(self) -> list[str]:
        return [u["enrollment_number"] for u in TEST_DEBUG_ACCOUNTS] + [
            s["enrollment_number"] for s in build_matrix_user_specs()
        ]

    def _reset_demo_records(self):
        demo_enrollments = self._all_demo_enrollments()
        demo_users = list(User.objects.filter(enrollment_number__in=demo_enrollments))
        if not demo_users:
            return
        with transaction.atomic():
            RideRequest.objects.filter(creator__in=demo_users).delete()
            if connection.vendor == "postgresql":
                from accommodate.models import (
                    AccommodationApplicationObjection,
                    AccommodationComplaint,
                    AccommodationGroup,
                    AccommodationGroupOwnershipEvent,
                    AccommodationJoinApplication,
                    AccommodationMembership,
                    AccommodationMembershipDateChange,
                    AccommodationReview,
                    AccommodationReviewInvitation,
                    AccommodationStayLocation,
                )
                demo_groups = AccommodationGroup.objects.filter(initiated_by__in=demo_users)
                AccommodationApplicationObjection.objects.filter(application__group__in=demo_groups).delete()
                AccommodationReview.objects.filter(invitation__qualifying_membership__group__in=demo_groups).delete()
                AccommodationComplaint.objects.filter(invitation__qualifying_membership__group__in=demo_groups).delete()
                AccommodationReviewInvitation.objects.filter(qualifying_membership__group__in=demo_groups).delete()
                AccommodationJoinApplication.objects.filter(group__in=demo_groups).delete()
                AccommodationMembershipDateChange.objects.filter(membership__group__in=demo_groups).delete()
                AccommodationMembership.objects.filter(group__in=demo_groups).delete()
                AccommodationGroupOwnershipEvent.objects.filter(group__in=demo_groups).delete()
                demo_groups.delete()
                AccommodationStayLocation.objects.filter(
                    name__in=[
                        "Indiranagar 100ft Road PG",
                        "Madhapur Student Residence",
                        "Hauz Khas Study Flats",
                        "Kothrud Cozy Nest",
                        "Powai Intern Suites",
                    ]
                ).delete()
            PhysicalVerificationRequest.objects.filter(user__in=demo_users).delete()
            AccountApplication.objects.filter(enrollment_number__in=demo_enrollments).delete()
            Announcement.objects.filter(created_by__in=demo_users).delete()
            PlatformFeedback.objects.filter(user__in=demo_users).delete()
            DirectMessage.objects.filter(sender__in=demo_users).delete()
            Friendship.objects.filter(user1__in=demo_users).delete()
            Friendship.objects.filter(user2__in=demo_users).delete()
        self.stdout.write(self.style.WARNING("[DEMO SEED] Cleared prior demo fixtures."))

    def _seed_test_debug_users(self, hashed_pw: str) -> dict[str, User]:
        created_map: dict[str, User] = {}
        for spec in TEST_DEBUG_ACCOUNTS:
            enr = spec["enrollment_number"]
            user, created = User.objects.get_or_create(
                enrollment_number=enr,
                defaults={
                    "username": enr,
                    "first_name": spec["first_name"],
                    "last_name": spec["last_name"],
                    "email": spec["email"],
                    "phone_number": spec["phone_number"],
                    "gender": spec["gender"],
                    "verified": spec["verified"],
                    "is_staff": spec["is_staff"],
                    "is_superuser": spec["is_superuser"],
                    "is_active": True,
                    "two_factor_enabled": False,
                    "bio": spec["bio"],
                    "rides_completed": 4 if spec["verified"] else 0,
                    "on_time_count": 4 if spec["verified"] else 0,
                },
            )
            if created or not user.check_password(DEMO_PASSWORD):
                user.password = hashed_pw
                user.two_factor_enabled = False
                user.verified = spec["verified"]
                user.is_staff = spec["is_staff"]
                user.is_superuser = spec["is_superuser"]
                user.gender = spec["gender"]
                user.bio = spec["bio"]
                user.save()
            created_map[enr] = user
        return created_map

    def _seed_matrix_users(self, matrix_specs: list[dict], hashed_pw: str) -> list[User]:
        target_enrs = [s["enrollment_number"] for s in matrix_specs]
        existing = {
            u.enrollment_number: u
            for u in User.objects.filter(enrollment_number__in=target_enrs)
        }
        to_create = []
        now = timezone.now()
        for spec in matrix_specs:
            enr = spec["enrollment_number"]
            if enr in existing:
                continue
            to_create.append(
                User(
                    enrollment_number=enr,
                    username=enr,
                    password=hashed_pw,
                    first_name=spec["first_name"],
                    last_name=spec["last_name"],
                    email=spec["email"],
                    phone_number=spec["phone_number"],
                    branch=spec["branch"],
                    degree=spec["degree"],
                    joining_year=spec["joining_year"],
                    roll_number=spec["roll_number"],
                    gender=spec["gender"],
                    verified=spec["verified"],
                    is_staff=False,
                    is_superuser=False,
                    is_active=True,
                    two_factor_enabled=False,
                    last_seen=now,
                    bio=f"{spec['degree']} in {spec['branch']} ({spec['joining_year']} batch).",
                    rides_completed=2 if spec["verified"] else 0,
                    on_time_count=2 if spec["verified"] else 0,
                )
            )
        if to_create:
            User.objects.bulk_create(to_create, batch_size=250)
        return list(User.objects.filter(enrollment_number__in=target_enrs).order_by("enrollment_number"))

    def _seed_social_and_notices(self, debug_users: dict[str, User], matrix_users: list[User]):
        admin_m1 = debug_users["20XXBCSE001"]
        admin_m2 = debug_users["20XXBECE002"]
        admin_f1 = debug_users["20XXBCSE003"]
        admin_f2 = debug_users["20XXBITE004"]
        stud_m1 = debug_users["20XXBECE005"]
        stud_m2 = debug_users["20XXBMEC006"]
        stud_f1 = debug_users["20XXBMME007"]
        stud_f2 = debug_users["20XXBCHE008"]

        # Same-type pairs + cross-pair friendships for relation testing
        friend_pairs = [
            (admin_m1, admin_m2),
            (admin_f1, admin_f2),
            (stud_m1, stud_m2),
            (stud_f1, stud_f2),
            (stud_m1, stud_f1),
            (admin_m1, stud_m1),
        ]
        if len(matrix_users) >= 6:
            friend_pairs.extend([
                (stud_m1, matrix_users[0]),
                (stud_f1, matrix_users[3]),
            ])

        for a, b in friend_pairs:
            u1, u2 = (a, b) if a.id < b.id else (b, a)
            Friendship.objects.get_or_create(user1=u1, user2=u2)

        dm_threads = [
            (stud_m1, stud_m2, "Hey Arjun, taking the Friday cab to Srinagar Airport?", True),
            (stud_m2, stud_m1, "Yes Kabir! Let's confirm spots in Coordinate.", False),
            (stud_f1, stud_f2, "Hi Priya, want to pair up on the Bengaluru internship stay?", True),
            (stud_f2, stud_f1, "Definitely Meera, sending my stay dates now!", False),
            (admin_m1, admin_m2, "Vikram, please check the pending verification queue when free.", True),
            (admin_f1, admin_f2, "Neha, feedback attachments look clean after migration 0026.", True),
        ]
        for sender, rcpt, text, is_read in dm_threads:
            if not DirectMessage.objects.filter(sender=sender, recipient=rcpt, content=text).exists():
                DirectMessage.objects.create(sender=sender, recipient=rcpt, content=text, is_read=is_read)

        notices = [
            (
                "Welcome to Campus Nexus Local Demo",
                "Explore 240+ matrix student profiles (2024-2028 across 8 branches), paired admin/student debug accounts, Coordinate rides, and Accommodate groups.",
                "INFO",
                "ALL",
                "",
                "/services/",
                "Browse Services",
            ),
            (
                "Summer Internship Housing Groups Open",
                "Accommodate date-overlap safeguards are active across Bengaluru, Hyderabad, Delhi, Pune, and Mumbai stay groups.",
                "SUCCESS",
                "SET",
                "STUDENTS",
                "/accommodate/groups/",
                "Explore Stays",
            ),
            (
                "Airport & Station Commute Protocol",
                "Review co-rider reliability badges before departure and share live ride chat updates cleanly.",
                "WARNING",
                "ALL",
                "",
                "/coordinate/rides/",
                "View Rides",
            ),
            (
                "CSE & ITE Senior Tech Briefing",
                "Targeted academic branch announcement demo for CSE and ITE cohorts.",
                "INFO",
                "FILTERED",
                "CSE,ITE",
                "/directory/",
                "Open Directory",
            ),
        ]
        for title, content, priority, target_type, branches, action_url, action_label in notices:
            Announcement.objects.get_or_create(
                title=title,
                defaults={
                    "content": content,
                    "priority": priority,
                    "target_type": target_type,
                    "target_branches": branches,
                    "action_url": action_url,
                    "action_label": action_label,
                    "created_by": admin_m1,
                    "is_active": True,
                    "expires_at": timezone.now() + timedelta(days=30),
                },
            )

        if not Contributor.objects.filter(is_active=True).exists():
            Contributor.objects.get_or_create(
                enrollment_number=admin_m1.enrollment_number,
                defaults={
                    "user": admin_m1,
                    "name": f"{admin_m1.first_name} {admin_m1.last_name}",
                    "role": "Platform Maintainer (Demo)",
                    "bio": "Core engineering and operations.",
                    "nominated_by": admin_m1,
                    "is_active": True,
                },
            )

    def _seed_verification_queue(self, debug_users: dict[str, User], matrix_users: list[User]):
        unverified_m = debug_users["20XXBCIV009"]
        unverified_f = debug_users["20XXBELE010"]

        for idx, u in enumerate((unverified_m, unverified_f), start=1):
            PhysicalVerificationRequest.objects.get_or_create(
                user=u,
                status="PENDING",
                defaults={
                    "contact_email": u.email,
                    "contact_phone": u.phone_number,
                    "student_notes": f"Seeded verification request #{idx} for admin approval testing.",
                },
            )

        sample_applicants = [
            ("2028BCSE701", "Ishaan Patel", "app.demo1@campus.demo", "9200000001", "M"),
            ("2028BITE702", "Kavya Sen", "app.demo2@campus.demo", "9200000002", "F"),
        ]
        for idx, (enr, fname, email, phone, gender) in enumerate(sample_applicants, start=1):
            AccountApplication.objects.get_or_create(
                enrollment_number=enr,
                defaults={
                    "full_name": fname,
                    "email": email,
                    "phone_number": phone,
                    "gender": gender,
                    "password": make_password(DEMO_PASSWORD),
                    "application_number": f"APP-DEMO-{idx:04d}",
                    "phone_verified": True,
                    "approved": False,
                },
            )

    def _seed_coordinate_rides(self, debug_users: dict[str, User], matrix_users: list[User]):
        admin_m1 = debug_users["20XXBCSE001"]
        admin_f1 = debug_users["20XXBCSE003"]
        stud_m1 = debug_users["20XXBECE005"]
        stud_m2 = debug_users["20XXBMEC006"]
        stud_f1 = debug_users["20XXBMME007"]
        stud_f2 = debug_users["20XXBCHE008"]

        verified_matrix = [u for u in matrix_users if u.verified]
        if RideRequest.objects.filter(creator__in=[stud_m1, stud_m2, stud_f1, stud_f2, admin_m1]).exists():
            return

        now = timezone.now()
        # 1. Open Mixed ride (host M1, confirmed F1 & M2, pending matrix user)
        r1 = RideRequest.objects.create(
            creator=stud_m1,
            route="NIT_TO_AIRPORT",
            visibility="MIXED",
            departure_time=now + timedelta(days=1, hours=6),
            total_spots=4,
            status="OPEN",
            share_chat_history=True,
        )
        RideParticipant.objects.create(ride=r1, user=stud_m1, status=ParticipantStatus.CONFIRMED, note="Host")
        RideParticipant.objects.create(ride=r1, user=stud_f1, status=ParticipantStatus.CONFIRMED, note="1 backpack")
        RideParticipant.objects.create(ride=r1, user=stud_m2, status=ParticipantStatus.PENDING, note="Check luggage")
        RideMessage.objects.create(ride=r1, author=stud_m1, content="Cab booked for 09:00 AM at Main Gate.")
        RideMessage.objects.create(ride=r1, author=stud_f1, content="I will be there 10 mins early!")

        # 2. Girls Only Airport -> NIT (host F1, confirmed F2)
        r2 = RideRequest.objects.create(
            creator=stud_f1,
            route="AIRPORT_TO_NIT",
            visibility="GIRLS",
            departure_time=now + timedelta(days=2, hours=4),
            total_spots=3,
            status="OPEN",
        )
        RideParticipant.objects.create(ride=r2, user=stud_f1, status=ParticipantStatus.CONFIRMED)
        RideParticipant.objects.create(ride=r2, user=stud_f2, status=ParticipantStatus.CONFIRMED)

        # 3. Boys Only NIT -> Station (host M2)
        r3 = RideRequest.objects.create(
            creator=stud_m2,
            route="NIT_TO_STATION",
            visibility="BOYS",
            departure_time=now + timedelta(days=3, hours=2),
            total_spots=4,
            status="OPEN",
        )
        RideParticipant.objects.create(ride=r3, user=stud_m2, status=ParticipantStatus.CONFIRMED)
        if verified_matrix:
            RideParticipant.objects.create(ride=r3, user=verified_matrix[0], status=ParticipantStatus.WAITLISTED)

        # 4. Friends Only Station -> NIT (host F2)
        r4 = RideRequest.objects.create(
            creator=stud_f2,
            route="STATION_TO_NIT",
            visibility="FRIENDS",
            departure_time=now + timedelta(days=4, hours=5),
            total_spots=3,
            status="OPEN",
        )
        RideParticipant.objects.create(ride=r4, user=stud_f2, status=ParticipantStatus.CONFIRMED)

        # 5. Full Custom Route (host admin M1 + admin F1)
        r5 = RideRequest.objects.create(
            creator=admin_m1,
            route="CUSTOM",
            custom_from_location="NIT Srinagar Main Gate",
            custom_to_location="Lal Chowk Clock Tower",
            visibility="MIXED",
            departure_time=now + timedelta(days=1, hours=10),
            total_spots=2,
            status="FULL",
        )
        RideParticipant.objects.create(ride=r5, user=admin_m1, status=ParticipantStatus.CONFIRMED)
        RideParticipant.objects.create(ride=r5, user=admin_f1, status=ParticipantStatus.CONFIRMED)

        # 6. Completed ride with 2-way reliability review
        r6 = RideRequest.objects.create(
            creator=stud_m1,
            route="NIT_TO_AIRPORT",
            visibility="MIXED",
            departure_time=now - timedelta(days=5),
            total_spots=3,
            status="COMPLETED",
        )
        RideParticipant.objects.create(ride=r6, user=stud_m1, status=ParticipantStatus.CONFIRMED)
        RideParticipant.objects.create(ride=r6, user=stud_m2, status=ParticipantStatus.CONFIRMED)
        RideReview.objects.create(
            ride=r6,
            reviewer=stud_m1,
            reviewed_user=stud_m2,
            rating=5,
            punctuality_rating=5,
            communication_rating=5,
            reliability_rating=5,
            grievance="NONE",
        )

        # 7. Additional cohort rides across years/branches for directory & filter richness
        for idx, host in enumerate(verified_matrix[:6]):
            route = ("NIT_TO_AIRPORT", "AIRPORT_TO_NIT", "NIT_TO_STATION")[idx % 3]
            vis = "BOYS" if host.gender == "M" and idx % 2 == 0 else ("GIRLS" if host.gender == "F" and idx % 2 == 0 else "MIXED")
            ride = RideRequest.objects.create(
                creator=host,
                route=route,
                visibility=vis,
                departure_time=now + timedelta(days=5 + idx, hours=3),
                total_spots=3 + (idx % 2),
                status="OPEN",
            )
            RideParticipant.objects.create(ride=ride, user=host, status=ParticipantStatus.CONFIRMED)

    def _seed_accommodate_groups(self, debug_users: dict[str, User], matrix_users: list[User]):
        from psycopg.types.range import Range
        from accommodate.models import (
            AccommodationGroup,
            AccommodationStayLocation,
            AdmissionMode,
            CostBasis,
        )
        from accommodate.services.application_service import submit_application
        from accommodate.services.group_service import create_group

        stud_m1 = debug_users["20XXBECE005"]
        stud_m2 = debug_users["20XXBMEC006"]
        stud_f1 = debug_users["20XXBMME007"]
        stud_f2 = debug_users["20XXBCHE008"]
        verified_matrix = [u for u in matrix_users if u.verified]

        if AccommodationGroup.objects.filter(initiated_by__in=[stud_m1, stud_m2, stud_f1, stud_f2]).exists():
            return

        locations = {
            "blr": AccommodationStayLocation.objects.get_or_create(
                name="Indiranagar 100ft Road PG",
                defaults={
                    "formatted_address": "100 Feet Road, Indiranagar, Bengaluru",
                    "city": "Bengaluru",
                    "location_within_city": "Indiranagar",
                    "is_seeded": True,
                },
            )[0],
            "hyd": AccommodationStayLocation.objects.get_or_create(
                name="Madhapur Student Residence",
                defaults={
                    "formatted_address": "Ayyappa Society, Madhapur, Hyderabad",
                    "city": "Hyderabad",
                    "location_within_city": "Madhapur / Hitech City",
                    "is_seeded": True,
                },
            )[0],
            "del": AccommodationStayLocation.objects.get_or_create(
                name="Hauz Khas Study Flats",
                defaults={
                    "formatted_address": "Kalu Sarai, Hauz Khas, New Delhi",
                    "city": "New Delhi",
                    "location_within_city": "Hauz Khas",
                    "is_seeded": True,
                },
            )[0],
            "pun": AccommodationStayLocation.objects.get_or_create(
                name="Kothrud Cozy Nest",
                defaults={
                    "formatted_address": "Paud Road, Kothrud, Pune",
                    "city": "Pune",
                    "location_within_city": "Kothrud",
                    "is_seeded": True,
                },
            )[0],
            "bom": AccommodationStayLocation.objects.get_or_create(
                name="Powai Intern Suites",
                defaults={
                    "formatted_address": "Hiranandani Gardens, Powai, Mumbai",
                    "city": "Mumbai",
                    "location_within_city": "Powai",
                    "is_seeded": True,
                },
            )[0],
        }

        today = date.today()
        g_blr = create_group(
            creator=stud_f1,
            title="Summer Internship 2BHK — Indiranagar",
            destination_city="Bengaluru",
            location_within_city="Indiranagar",
            creator_planned_stay=Range(today + timedelta(days=20), today + timedelta(days=80), bounds="[]"),
            lodging_name="Indiranagar 100ft Road PG",
            description="2 mins from Indiranagar Metro; looking for fellow summer interns.",
            member_limit=3,
            admission_mode=AdmissionMode.MANUAL,
            stay_location=locations["blr"],
            estimated_cost_amount=Decimal("12500.00"),
            estimated_cost_basis=CostBasis.PER_PERSON_MONTH,
            cost_note="Includes Wi-Fi & housekeeping",
        )
        create_group(
            creator=stud_m1,
            title="Summer Research Shared Stay — Hitech City",
            destination_city="Hyderabad",
            location_within_city="Madhapur",
            creator_planned_stay=Range(today + timedelta(days=25), today + timedelta(days=95), bounds="[]"),
            lodging_name="Madhapur Student Residence",
            description="Quiet twin sharing near tech corridor.",
            member_limit=3,
            admission_mode=AdmissionMode.AUTO,
            stay_location=locations["hyd"],
            estimated_cost_amount=Decimal("9500.00"),
            estimated_cost_basis=CostBasis.PER_PERSON_MONTH,
        )
        create_group(
            creator=stud_m2,
            title="GATE / UPSC Prep Flat — Hauz Khas",
            destination_city="New Delhi",
            location_within_city="Hauz Khas",
            creator_planned_stay=Range(today + timedelta(days=30), today + timedelta(days=120), bounds="[]"),
            lodging_name="Hauz Khas Study Flats",
            description="Walkable to coaching libraries and metro.",
            member_limit=4,
            admission_mode=AdmissionMode.MANUAL,
            stay_location=locations["del"],
            estimated_cost_amount=Decimal("11000.00"),
            estimated_cost_basis=CostBasis.PER_PERSON_MONTH,
        )
        create_group(
            creator=stud_f2,
            title="Pune Engineering Intern Co-Living — Kothrud",
            destination_city="Pune",
            location_within_city="Kothrud",
            creator_planned_stay=Range(today + timedelta(days=35), today + timedelta(days=95), bounds="[]"),
            lodging_name="Kothrud Cozy Nest",
            description="Furnished 2BHK with kitchen access.",
            member_limit=3,
            admission_mode=AdmissionMode.AUTO,
            stay_location=locations["pun"],
            estimated_cost_amount=Decimal("8800.00"),
            estimated_cost_basis=CostBasis.PER_PERSON_MONTH,
        )
        if verified_matrix:
            create_group(
                creator=verified_matrix[0],
                title="Powai Fintech Intern Apartment",
                destination_city="Mumbai",
                location_within_city="Powai",
                creator_planned_stay=Range(today + timedelta(days=40), today + timedelta(days=100), bounds="[]"),
                lodging_name="Powai Intern Suites",
                description="Close to lakefront & IIT Bombay gate.",
                member_limit=2,
                admission_mode=AdmissionMode.MANUAL,
                stay_location=locations["bom"],
                estimated_cost_amount=Decimal("16000.00"),
                estimated_cost_basis=CostBasis.PER_PERSON_MONTH,
            )

        # Sample pending application from stud_f2 (whose own Pune stay starts at +35, wait: use non-overlapping +100..+120)
        submit_application(
            group_id=g_blr.id,
            applicant=stud_f2,
            requested_stay=Range(today + timedelta(days=100), today + timedelta(days=130), bounds="[]"),
            message="Interested in extending Bengaluru stay after Pune rotation!",
        )

    def _seed_feedback(self, debug_users: dict[str, User], matrix_users: list[User]):
        stud_m1 = debug_users["20XXBECE005"]
        stud_m2 = debug_users["20XXBMEC006"]
        stud_f1 = debug_users["20XXBMME007"]
        stud_f2 = debug_users["20XXBCHE008"]

        entries = [
            (stud_f1, "FEATURE", "COORDINATE", "RESOLVED", "Dark & Light theme contrast polish", "Verified WCAG AA contrast across light mode accent cards."),
            (stud_m1, "FEATURE", "ACCOMMODATE", "IN_REVIEW", "Filter stays by monthly budget ceiling", "Allow sorting/filtering Accommodate stays by per-person monthly estimate."),
            (stud_m2, "GENERAL", "UI_UX", "OPEN", "Keyboard shortcuts for quick search", "Pressing '/' on Directory or Rides could focus the search bar."),
            (stud_f2, "BUG", "CHAT", "RESOLVED", "Mark messages read immediately on open", "Confirmed unread counters update over WebSocket cleanly."),
            (stud_m1, "PROPOSAL", "OTHER", "OPEN", "Semester timetable sharing widget", "Allow batchmates to compare elective slots cleanly."),
        ]
        for author, f_type, mod, status, title, desc in entries:
            PlatformFeedback.objects.get_or_create(
                title=title,
                defaults={
                    "user": author,
                    "reported_by": author,
                    "submitter_name": f"{author.first_name} {author.last_name}",
                    "submitter_contact": author.enrollment_number,
                    "feedback_type": f_type,
                    "module_category": mod,
                    "title": title,
                    "description": desc,
                    "status": status,
                },
            )

    def _write_demo_md(self, out_path: Path, port: int, matrix_specs: list[dict]):
        lines = [
            "# Campus Nexus — Local Demo Guide & Test Credentials",
            "",
            "- **Local Server URL:** http://localhost:{port}/ (also http://127.0.0.1:{port}/)".format(port=port),
            f"- **Django Admin:** http://localhost:{port}/admin/",
            f"- **Shared Password (All Demo & Test Accounts):** `{DEMO_PASSWORD}`",
            "- **2FA:** Disabled on demo/test accounts for instant sign-in.",
            "",
            "## Quick Launch (`demo.ps1`)",
            "",
            "On Windows PowerShell after cloning the repository, bootstrap everything (virtualenv, dependencies, `.env`, PostgreSQL databases, migrations, demo users, curriculum, `LORE/` archive, and localhost server) with one command:",
            "",
            "```powershell",
            "Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force",
            ".\\demo.ps1",
            "```",
            "",
            "Optional flags: `-Port 8080`, `-ResetDemoData`, `-SkipInstall`, `-NoLaunch`, `-NoOpen`.",
            "",
            "---",
            "",
            "## 1. Test & Debug Accounts (Paired by Role & Gender)",
            "",
            "Two accounts of each category (Male Admin, Female Admin, Male Student, Female Student) are pre-connected for testing friendships, chats, ride sharing, stay applications, and governance workflows.",
            "",
            "| Category | Enrollment / Username | Password | Name | Verified | Staff / Superuser |",
            "|---|---|---|---|---|---|",
        ]
        for acc in TEST_DEBUG_ACCOUNTS:
            ver = "Yes" if acc["verified"] else "No (Pending)"
            admin_flag = "Yes (Admin)" if acc["is_superuser"] else "No"
            lines.append(
                f"| {acc['category']} | `{acc['enrollment_number']}` | `{DEMO_PASSWORD}` | {acc['first_name']} {acc['last_name']} | {ver} | {admin_flag} |"
            )

        lines.extend([
            "",
            "- **Guest Demo Mode:** Click **Guest Demo** on the login page (`GUEST_DEMO` sandboxed read-only/isolated session).",
            "",
            "---",
            "",
            "## 2. Extensive Demo Matrix (240 Bachelors Accounts Across 2024–2028)",
            "",
            "Three Bachelors (`B`) users exist for **every** `(Year, Branch, Gender)` combination (`5 years × 8 branches × 2 genders × 3 users = 240` accounts):",
            "",
            f"- **Years:** {', '.join(str(y) for y in MATRIX_YEARS)}",
            f"- **Branches:** {', '.join(MATRIX_BRANCHES)}",
            "- **Degree:** Bachelors (`B`) only",
            "- **Per-Cell Rolls:**",
            "  - **Male (`M`):** `<YEAR>B<BRANCH>801` (Verified), `<YEAR>B<BRANCH>802` (Verified), `<YEAR>B<BRANCH>803` (Unverified)",
            "  - **Female (`F`):** `<YEAR>B<BRANCH>901` (Verified), `<YEAR>B<BRANCH>902` (Verified), `<YEAR>B<BRANCH>903` (Unverified)",
            "",
            "### Sample Matrix Enrollments",
            "",
            "| Year | Branch | Gender | Sample Enrollment | Degree | Verified | Password |",
            "|---|---|---|---|---|---|---|",
        ])
        for s in matrix_specs[:12]:
            lines.append(
                f"| {s['joining_year']} | {s['branch']} | {s['gender']} | `{s['enrollment_number']}` | {s['degree']} | {'Yes' if s['verified'] else 'No'} | `{DEMO_PASSWORD}` |"
            )

        lines.extend([
            "",
            "*(Full matrix spans all 240 combinations following `<YEAR>B<BRANCH><801-803 for M | 901-903 for F>`.)*",
            "",
            "---",
            "",
            "## 3. Useful CLI Flags",
            "",
            "- Reset & re-seed demo data cleanly: `.\\demo.ps1 -ResetDemoData`",
            "- Custom port: `.\\demo.ps1 -Port 8080`",
            "- Seed/migrate without starting the server: `.\\demo.ps1 -NoLaunch`",
            "",
        ])
        out_path.write_text("\n".join(lines), encoding="utf-8")
