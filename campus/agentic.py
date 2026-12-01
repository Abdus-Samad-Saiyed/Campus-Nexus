from django.http import HttpResponse, JsonResponse
from django.conf import settings
from campus.learn_more import LEARN_MORE_TOPICS

# Today's date for sitemap <lastmod> (updated at deploy time via settings)
_SITEMAP_LASTMOD = "2026-12-01"


def _base_url(request) -> str:
    """Resolve active scheme + host for dynamic discovery endpoints."""
    try:
        host = request.get_host()
    except Exception:
        host = ""
    if not host or host == "testserver":
        return "https://dev.campus-nexus.online"
    scheme = "https" if request.is_secure() else (request.scheme or "https")
    return f"{scheme}://{host}"


def _canonical_base() -> str:
    """Return the pinned canonical base URL from settings (for sitemaps, robots, etc.)."""
    return getattr(settings, "CANONICAL_SITE_URL", "https://dev.campus-nexus.online")


def robots_txt(request):
    base = _canonical_base()
    lines = [
        "# Web Crawlers & AI Agents:",
        f"# To explore the full interactive site layout safely without credentials, visit {base}/demo/ (ephemeral Guest Demo sandbox).",
        f"# Chatbot & agent documentation: {base}/llms.txt",
        f"# Agents with credentials can authenticate directly via POST {base}/api/v1/auth/login/ or {base}/login/.",
        "User-agent: *",
        "Allow: /",
        "Allow: /demo/",
        "Allow: /guest-demo/",
        "Allow: /api/v1/auth/login/",
        "Disallow: /operations/",
        "Disallow: /admin/",
        "Disallow: /auth/",
        "Disallow: /otp/",
        "Disallow: /dashboard/",
        "Disallow: /settings/",
        "Disallow: /profile/",
        "Disallow: /messages/",
        "Disallow: /friends/",
        "Disallow: /demo/exit/",
        "",
        f"Sitemap: {base}/sitemap.xml",
        f"Agentmap: {base}/.well-known/ard.json",
    ]
    return HttpResponse("\n".join(lines), content_type="text/plain; charset=utf-8")


def sitemap_xml(request):
    base = _canonical_base()
    static_paths = [
        ("/", "1.0", "daily"),
        ("/about/", "0.8", "monthly"),
        ("/services/", "0.8", "weekly"),
        ("/coordinate/", "0.9", "daily"),
        ("/accommodate/", "0.9", "daily"),
        ("/learn-more/", "0.8", "monthly"),
        ("/contributors/", "0.6", "monthly"),
        ("/feedback/", "0.6", "weekly"),
        ("/contact/", "0.6", "monthly"),
    ]
    for slug in LEARN_MORE_TOPICS:
        static_paths.append((f"/learn-more/{slug}/", "0.7", "monthly"))

    url_entries = []
    for path, priority, changefreq in static_paths:
        url_entries.append(
            f"  <url>\n"
            f"    <loc>{base}{path}</loc>\n"
            f"    <lastmod>{_SITEMAP_LASTMOD}</lastmod>\n"
            f"    <changefreq>{changefreq}</changefreq>\n"
            f"    <priority>{priority}</priority>\n"
            f"  </url>"
        )

    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(url_entries)
        + "\n</urlset>\n"
    )
    return HttpResponse(xml, content_type="application/xml; charset=utf-8")


def llms_txt(request):
    base = _base_url(request)
    topic_lines = "\n".join(
        f"- [{data['title']}]({base}/learn-more/{slug}/): {data['simple_summary']}"
        for slug, data in LEARN_MORE_TOPICS.items()
    )
    text = f"""# Campus Nexus — AI Chatbot & Agent Guide
> Centralized student digital mobility and campus services platform for NIT Srinagar (ride-sharing via Coordinate, internship/flatmate stay groups via Accommodate, and verified student identity).

- **Core Domain**: {base}
- **Sitemap**: {base}/sitemap.xml
- **Agent Discovery (ARD)**: {base}/.well-known/ard.json

## 1. Exploring Layout Without Credentials (For Crawlers & Chatbots)
- **Guest Demo Entry**: `GET {base}/demo/` (or `{base}/guest-demo/`)
  - Automatically signs in as an isolated, ephemeral `GUEST_DEMO` sandbox user with student PII redacted.
  - Supports `?next=` to inspect specific authenticated layouts, e.g.:
    - `{base}/demo/?next=/coordinate/rides/` (Ride listings & filters layout)
    - `{base}/demo/?next=/accommodate/groups/` (Stay & flatmate groups layout)
    - `{base}/demo/?next=/dashboard/` (Authenticated student dashboard layout)
  - Exit sandbox cleanly with `GET {base}/demo/exit/`.

## 2. Direct Access for Agents Given User Credentials
Agents provided with student credentials (`enrollment_number` or campus `email`, plus `password`) can interact directly via either the JSON REST API or standard web forms:

### Option A: JSON REST API v1 (Recommended, no CSRF required)
1. **Login**: `POST {base}/api/v1/auth/login/`
   - Body (JSON): `{{"enrollment_number": "2024BCSE065", "password": "..."}}` (also accepts `"email"` or `"username"`, plus `"otp"` if 2FA is enabled).
   - Response returns `data.token` (`Bearer` token) and sets a session cookie.
2. **Authenticated Requests**: Pass `Authorization: Bearer <token>` (or reuse the session cookie):
   - `GET {base}/api/v1/me/` — Current student profile & stats
   - `GET {base}/api/v1/rides/` — Active ride listings (`?route=NIT_TO_AIRPORT|AIRPORT_TO_NIT|NIT_TO_STATION|STATION_TO_NIT|CUSTOM`)
   - `POST {base}/api/v1/rides/create/` — Publish a new ride
   - `POST {base}/api/v1/rides/<id>/join/` — Request to join a ride
   - `GET {base}/api/v1/my-rides/` — User's created/joined rides
   - `GET {base}/api/v1/accommodate/groups/` — Internship & PG stay groups
   - `POST {base}/api/v1/auth/logout/` — End session

### Option B: Browser / Web Form Login
- `GET {base}/login/` -> `POST {base}/login/` with `username` (enrollment number or email), `password`, and `csrfmiddlewaretoken`.
- Interactive HTML forms include semantic `toolname` and `tooldescription` attributes (`student_login`, `create_ride`, `filter_rides`, `join_ride`, `send_ride_message`, `send_direct_message`, `search_students`, `create_student_account`).

## 3. Public Pages & Knowledge Base
- **Landing**: {base}/
- **About**: {base}/about/
- **Service Directory**: {base}/services/
- **Coordinate (Ride Sharing)**: {base}/coordinate/
- **Accommodate (Stay Groups)**: {base}/accommodate/
- **Contributors**: {base}/contributors/
- **Feedback & Bug Tracker**: {base}/feedback/
- **Contact**: {base}/contact/

### Technical & Security Knowledge Base
{topic_lines}
"""
    return HttpResponse(text.strip() + "\n", content_type="text/plain; charset=utf-8")


def ard_json(request):
    base = _base_url(request)
    host = base.split("://", 1)[-1]
    manifest = {
        "$schema": "https://raw.githubusercontent.com/ards-project/ard-spec/main/spec/schemas/ard-entry.schema.json",
        "specVersion": "1.0",
        "host": {
            "displayName": "Campus Nexus",
            "identifier": f"did:web:{host}",
        },
        "entries": [
            {
                "identifier": "urn:air:campus-nexus.online:demo",
                "displayName": "Campus Nexus Guest Demo Sandbox",
                "type": "text/html",
                "url": f"{base}/demo/",
                "description": "Isolated, credential-free ephemeral Guest Demo session for crawlers, chatbots, and visitors to inspect the authenticated UI layout.",
                "capabilities": ["ExploreLayout", "PreviewRides", "PreviewStays", "CreateEphemeralDemoRide"],
                "representativeQueries": [
                    "preview Campus Nexus layout without logging in",
                    "explore ride sharing and accommodation UI in demo mode"
                ]
            },
            {
                "identifier": "urn:air:campus-nexus.online:coordinate:rides",
                "displayName": "Campus Nexus Ride Coordination Service",
                "type": "application/mcp-server-card+json",
                "url": f"{base}/coordinate/",
                "description": "Real-time university ride pooling, seat reservations, route matching, and chat.",
                "capabilities": ["SearchRides", "CreateRide", "RequestJoin", "CoordinateChat"],
                "representativeQueries": [
                    "find shared rides leaving campus to the airport",
                    "offer an empty seat for my daily commute to university",
                    "search student carpools to Srinagar city center"
                ]
            },
            {
                "identifier": "urn:air:campus-nexus.online:accommodate:stays",
                "displayName": "Campus Nexus Accommodate Stay Groups",
                "type": "text/html",
                "url": f"{base}/accommodate/",
                "description": "Outstation internship flatmate and PG co-stay group discovery for university students.",
                "capabilities": ["SearchStayGroups", "CreateStayGroup", "ApplyToGroup"],
                "representativeQueries": [
                    "find student flatmates for summer internship",
                    "browse verified student stay groups"
                ]
            },
            {
                "identifier": "urn:air:campus-nexus.online:api:v1",
                "displayName": "Campus Nexus REST API v1",
                "type": "application/json",
                "url": f"{base}/api/v1/",
                "authEndpoint": f"{base}/api/v1/auth/login/",
                "llmsGuide": f"{base}/llms.txt",
                "description": "Versioned RESTful services for credentialed agents and mobile clients using Bearer token or cookie authentication.",
                "capabilities": ["StudentAuth", "TokenExchange", "RideAPI", "AccommodateAPI", "PushNotifications"],
                "representativeQueries": [
                    "log in as a student with enrollment number and password",
                    "fetch current student account status and active rides"
                ]
            }
        ]
    }
    return JsonResponse(manifest, json_dumps_params={"indent": 2})


def assetlinks_json(request):
    """Serve Android Digital Asset Links manifest at /.well-known/assetlinks.json.

    Browsers, Android WebAPK installers, and Google crawlers query this path to check
    domain-to-Android-app verification. Returning HTTP 200 with a JSON list prevents
    spurious 404 warnings while remaining configurable via settings.ANDROID_ASSET_LINKS.
    """
    links = getattr(settings, "ANDROID_ASSET_LINKS", [])
    return JsonResponse(links, safe=False, json_dumps_params={"indent": 2})


def indexnow_key_txt(request):
    """Serve the IndexNow verification key file for Bing / IndexNow instant indexing."""
    key = getattr(settings, "INDEXNOW_KEY", "")
    return HttpResponse(key, content_type="text/plain; charset=utf-8")
