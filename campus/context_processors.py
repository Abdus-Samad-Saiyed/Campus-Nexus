"""Campus-global template context processors."""

from django.conf import settings


def site_meta(request):
    """Inject canonical site URL into every template context.

    Usage in templates:
        {{ canonical_site_url }}{{ request.path }}
    """
    return {
        "canonical_site_url": getattr(settings, "CANONICAL_SITE_URL", "https://dev.campus-nexus.online"),
    }
