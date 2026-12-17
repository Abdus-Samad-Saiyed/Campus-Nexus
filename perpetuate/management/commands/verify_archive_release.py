"""Check the migrated archive and its public media behavior on staging."""

from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count, F
from django.urls import reverse

from perpetuate.models import ResourceAttachment, ResourceContribution, ResourceLike


class RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Command(BaseCommand):
    help = 'Verify archive vote totals and guest file access against the deployed HTTPS origin.'

    def add_arguments(self, parser):
        parser.add_argument('--health-url', required=True)

    def handle(self, *args, **options):
        location = urlsplit(options['health_url'])
        if location.scheme != 'https' or not location.hostname or location.username or location.password:
            raise CommandError('Provide the public HTTPS staging health URL.')
        origin = f'{location.scheme}://{location.netloc}'
        resources = ResourceContribution.objects.annotate(actual_votes=Count('likes'))
        if resources.exclude(likes_count=F('actual_votes')).exists():
            raise CommandError('One or more archive counters disagree with the stored votes.')
        sample = ResourceAttachment.objects.filter(
            resource__is_public_sample=True, resource__status='ACTIVE',
            stored_file__extension__in=('png', 'jpg', 'jpeg', 'webp', 'pdf'),
        ).first()
        if not sample:
            raise CommandError('Stage at least one public archive sample with an image or PDF before verification.')

        opener = build_opener(RejectRedirects())
        preview_path = reverse('perpetuate:preview_attachment', args=[sample.pk])
        original_path = reverse('perpetuate:download_attachment', args=[sample.pk])
        try:
            with opener.open(Request(origin + preview_path), timeout=20) as response:
                magic = response.read(12)
                if response.status != 200 or response.headers.get_content_type() != 'image/webp' or (
                    magic[:4] != b'RIFF' or magic[8:] != b'WEBP'
                ):
                    raise CommandError('The public preview did not deliver a WebP derivative.')
        except (URLError, TimeoutError) as exc:
            raise CommandError('The public preview could not be fetched.') from exc

        for path in (original_path, original_path + '?inline=1', sample.stored_file.file.url):
            # Read status and headers only. A regression must not download an original.
            try:
                with opener.open(Request(origin + path, headers={'Range': 'bytes=0-0'}), timeout=12) as response:
                    raise CommandError(f'Guest access unexpectedly returned HTTP {response.status} for an original.')
            except HTTPError as exc:
                with exc:
                    destination = urlsplit(exc.headers.get('Location', ''))
                    locked = (
                        exc.code in (301, 302, 303, 307, 308)
                        and destination.netloc in ('', location.netloc)
                        and destination.path in (reverse('login'), reverse('perpetuate:unlock_access'))
                    )
                    if not (locked or exc.code in (401, 403)):
                        raise CommandError('An original did not reach the expected sign-in or access-denied response.') from exc
            except (URLError, TimeoutError) as exc:
                raise CommandError('An original access check did not complete.') from exc
        self.stdout.write(self.style.SUCCESS(
            f'Archive counts match {ResourceLike.objects.count()} stored vote rows. '
            'The public derivative loads and guest original requests are blocked.'
        ))
