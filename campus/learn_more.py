"""Campus Nexus Educational & Technical Diagnostic Knowledge Base.

Provides student-friendly quick answers paired with deep technical explanations
for authentication, passkeys, telecom OTP limits, anti-lockout protection, and security policies.
"""

from typing import Any, Dict, Optional
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render

LEARN_MORE_TOPICS: Dict[str, Dict[str, Any]] = {
    "passkeys": {
        "slug": "passkeys",
        "title": "Why Campus Nexus Uses Biometric Passkeys",
        "badge": "Security & Speed",
        "badge_class": "badge-open",
        "read_time": "2 min read",
        "icon": "bi-fingerprint",
        "simple_summary": "Passkeys let you sign in with fingerprint, face unlock, or screen PIN instead of waiting for delayed or carrier-blocked SMS OTP codes.",
        "why_matters": "Every semester during high-traffic cab booking windows, hundreds of students try to log in simultaneously. SMS carriers throttle OTP messages, leaving students stranded. Passkeys work 100% locally on your device with zero carrier dependency.",
        "how_it_works_technical": (
            "Campus Nexus implements the W3C WebAuthn / FIDO2 public-key cryptography standard. "
            "When you register a passkey, your browser asks your device's Secure Enclave or Trusted Platform Module (TPM) "
            "to generate an asymmetric cryptographic key pair. The private key never leaves your physical device. "
            "Only the public key is sent to Campus Nexus. During sign-in, the server issues a high-entropy random challenge (32 bytes), "
            "which your device signs using its private key upon biometric confirmation. "
            "Because no shared secret or password ever travels across the network, passkeys are mathematically immune to phishing, SIM swapping, and credential stuffing."
        ),
        "steps_to_resolve": [
            "Open your personal Dashboard or Profile settings.",
            "Click the 'Set up fingerprint / face unlock' button.",
            "Touch your fingerprint sensor or verify with Windows Hello / Touch ID when prompted by your browser.",
            "Your passkey is saved. Future sign-ins will take under a second with zero SMS waiting.",
        ],
        "faq": [
            {
                "q": "Does Campus Nexus store my actual fingerprint or face scan?",
                "a": "No. Your biometric data never leaves your device's hardware chip (Apple Secure Enclave, Android Keystore, or Windows TPM). The browser only tells Campus Nexus whether your local biometric check passed or failed."
            },
            {
                "q": "What if I get a new phone or laptop?",
                "a": "You can register multiple passkeys across all your devices (Mac, Windows PC, iPhone, Android). If you switch devices, you can use your password or another registered passkey to sign in and add the new device."
            }
        ]
    },
    "otp-delay": {
        "slug": "otp-delay",
        "title": "What Happened to My SMS Verification Code?",
        "badge": "Telecom Delivery & Fallback",
        "badge_class": "badge-warning",
        "read_time": "2 min read",
        "icon": "bi-chat-left-dots",
        "simple_summary": "If your SMS or email code is delayed, telecom relays may be congested. Campus Nexus isolates relay errors per destination and routes codes via our online Operations Desk.",
        "why_matters": "Telecom networks and SMTP relays enforce strict daily quotas and rate limits. During peak demand, SMS or email gateways can throttle or reject bursts temporarily.",
        "how_it_works_technical": (
            "Campus Nexus protects OTP delivery with a per-destination 5-minute (300-second) circuit breaker on external relays. "
            "When an SMS or SMTP relay reports a delivery failure, quota error (e.g. SMTP 550 5.4.5), or rate limit (HTTP 429) "
            "for a recipient, only that destination enters a 5-minute relay cooldown so unrelated students are unaffected. "
            "OTPs remain valid for 5 minutes (300 seconds) and operators can assist verified students through the online Operations Desk."
        ),
        "steps_to_resolve": [
            "Wait 60 seconds and check your institute webmail inbox (including spam/junk) since dual-channel delivery uses email.",
            "If the code still does not arrive, contact our online Operations Desk via WhatsApp (+91 9149812345) or official email (asaiyed_2024bcse065@nitsri.ac.in).",
            "Once signed in, register a Biometric Passkey in Profile or Settings so you do not have to rely on SMS or email OTPs.",
        ],
        "faq": [
            {
                "q": "How long is a verification code valid?",
                "a": "Standard OTP codes remain valid for 5 minutes (300 seconds), with a 60-second cooldown between resend requests in production."
            }
        ]
    },
    "passkey-lockout": {
        "slug": "passkey-lockout",
        "title": "Anti-Lockout Protection: Why You Need at Least One Passkey",
        "badge": "Account Safeguard",
        "badge_class": "badge-info",
        "read_time": "1 min read",
        "icon": "bi-shield-lock",
        "simple_summary": "The system blocked you from deleting your passkey because it is your only one. You must add a replacement passkey before deleting your current one.",
        "why_matters": "Verified permanent accounts require biometric authentication for high-security operations. If you delete your only passkey, you could accidentally lock yourself out of your account if SMS delivery is down.",
        "how_it_works_technical": (
            "Campus Nexus enforces a strict Anti-Lockout Invariant at the database and API level. "
            "For permanent student accounts with two-factor authentication enabled, the system maintains a credential floor "
            "of at least one registered FIDO2 credential. Deletion requests that would reduce your passkey count to zero are "
            "atomically rejected with an HTTP 400 error. To swap devices or hardware keys, simply register your new device's "
            "passkey first. Once two or more passkeys exist on your account, you can freely remove the older one."
        ),
        "steps_to_resolve": [
            "In your Profile under 'Registered Biometric Keys', click 'Register Passkey'.",
            "Verify your identity and save the new device.",
            "Once the new passkey appears in the list, you can safely delete the old one.",
        ],
        "faq": [
            {
                "q": "Can I have passkeys on both my phone and laptop?",
                "a": "Yes! We strongly recommend having at least two passkeys registered: one on your primary laptop and one on your mobile phone."
            }
        ]
    },
    "profile-security": {
        "slug": "profile-security",
        "title": "Security Verification for Profile Edits",
        "badge": "Privacy Protection",
        "badge_class": "badge-open",
        "read_time": "2 min read",
        "icon": "bi-person-check",
        "simple_summary": "Before updating your phone number, password, or security toggles, Campus Nexus asks you to confirm it is really you using your fingerprint, face, or a quick code.",
        "why_matters": "If you leave your laptop open in the library or common room, another person could change your phone number or password and take over your account. Step-up verification stops unauthorized changes.",
        "how_it_works_technical": (
            "Campus Nexus implements Step-Up Re-Authentication with a sliding security grace window (30 minutes for passkey "
            "or password re-authentication, and 10 minutes after OTP step-up for contact updates). "
            "Modifications to sensitive attributes (phone number, password, passkey management, or security settings) require session elevation. "
            "Students with a registered biometric passkey can satisfy this challenge in one tap via WebAuthn assertion, "
            "recording a signed grace timestamp in your session (security_otp_verified_until) so updates work smoothly without repeated prompts."
        ),
        "steps_to_resolve": [
            "In the profile edit window, click 'Verify with Passkey / Biometrics'.",
            "Touch your fingerprint sensor or verify with Windows Hello / Touch ID.",
            "The security section turns green, indicating your session is unlocked.",
            "Update your details and click 'Save Profile'.",
        ],
        "faq": [
            {
                "q": "Do I need to verify every time I edit my bio or photo?",
                "a": "No. Non-sensitive edits like updating your short bio or changing your profile photo do not require security verification."
            }
        ]
    },
    "single-session": {
        "slug": "single-session",
        "title": "Simultaneous Multi-Platform Sessions & Device Limits",
        "badge": "Platform Policy",
        "badge_class": "badge-info",
        "read_time": "2 min read",
        "icon": "bi-laptop",
        "simple_summary": "Campus Nexus lets you stay signed in across up to 3 distinct OS platforms (Windows, Android, iOS, macOS, Linux, or Other) simultaneously.",
        "why_matters": "Sharing student accounts or leaving public lab machines logged in compromises peer safety during cab coordination. Only one active session is permitted per operating system platform.",
        "how_it_works_technical": (
            "Campus Nexus enforces an OS-based multi-platform concurrent session policy managed by UserPlatformSession: "
            "1. Sessions are classified by operating system platform (Windows, Android, iOS, macOS, Linux, or Other) via request headers and User-Agent. "
            "2. Signing in again on the same OS platform (for example, a second Windows browser or another Android device) replaces your previous session on that OS. "
            "3. Up to 3 distinct OS platforms can remain active simultaneously; authenticating on a 4th OS automatically evicts the least-recently-active session. "
            "This ensures that verified student identities in ride coordination and stay groups always reflect the authentic student."
        ),
        "steps_to_resolve": [
            "If your session was closed because you signed in from another device running the same OS, simply sign in again.",
            "Check your Active Platform Sessions card on your Profile page to see which OS platforms are currently signed in.",
        ],
        "faq": [
            {
                "q": "How long do sessions last?",
                "a": "Both standard browser sessions and installed PWA app sessions remain active for up to 14 days of inactivity (sliding idle timeout, or per configured SESSION_IDLE_TIMEOUT)."
            }
        ]
    }
}


def learn_more_view(request: HttpRequest, topic: Optional[str] = None) -> HttpResponse:
    """Educational help and diagnostic page explaining platform security and operational policies."""
    if not topic:
        return render(request, "nexus/learn_more_index.html", {"topics": LEARN_MORE_TOPICS.values()})

    slug = topic.strip().lower()
    topic_data = LEARN_MORE_TOPICS.get(slug)
    if not topic_data:
        raise Http404(f"Help topic '{slug}' not found.")

    return render(
        request,
        "nexus/learn_more.html",
        {
            "topic": topic_data,
            "all_topics": LEARN_MORE_TOPICS.values(),
            "current_slug": slug,
        },
    )
