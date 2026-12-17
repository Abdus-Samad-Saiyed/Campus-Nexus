"""Deliver pending Campus Nexus bug references to a private GitHub repository."""

import base64
import json
import os
import re
from datetime import timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import BugIssueDelivery


class RejectRedirects(HTTPRedirectHandler):
    """Keep GitHub credentials on api.github.com."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def github(path, token, payload=None):
    request = Request('https://api.github.com' + path, data=json.dumps(payload).encode() if payload is not None else None,
                      headers={'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github+json',
                               'Content-Type': 'application/json', 'X-GitHub-Api-Version': '2022-11-28'})
    with build_opener(RejectRedirects()).open(request, timeout=12) as response:
        return json.load(response)


def installation_token(repo):
    app_id = os.environ['NEXUS_GITHUB_APP_ID']
    installation = int(os.environ['NEXUS_GITHUB_INSTALLATION_ID'])
    key = serialization.load_pem_private_key(
        Path(os.environ['NEXUS_GITHUB_APP_KEY_FILE']).read_bytes(), password=None,
    )
    now = int(timezone.now().timestamp())

    def segment(value):
        return base64.urlsafe_b64encode(value).rstrip(b'=')

    message = b'.'.join((segment(b'{"alg":"RS256","typ":"JWT"}'),
                         segment(json.dumps({'iat': now - 30, 'exp': now + 480, 'iss': app_id}).encode())))
    signature = key.sign(message, padding.PKCS1v15(), hashes.SHA256())
    jwt = b'.'.join((message, segment(signature))).decode('ascii')
    return github(f'/app/installations/{installation}/access_tokens', jwt, {
        'repositories': [repo.split('/')[1]], 'permissions': {'issues': 'write'},
    })['token']


def deliver(job_id, repo, token, namespace):
    now = timezone.now()
    with transaction.atomic():
        job = BugIssueDelivery.objects.select_for_update().select_related('feedback').get(pk=job_id)
        if job.issue_number or job.next_attempt_at > now:
            return
        reconcile = job.awaiting_confirmation
        job.awaiting_confirmation = True
        job.attempts += 1
        job.next_attempt_at = now + timedelta(minutes=min(120, 2 ** min(job.attempts, 7)))
        job.save(update_fields=['awaiting_confirmation', 'attempts', 'next_attempt_at'])

    reference = f'{namespace}-BUG-{job.feedback_id}'
    pending = True
    issue_number = None
    error = ''
    try:
        if reconcile:
            search = github('/search/issues?' + urlencode({'q': f'repo:{repo} is:issue "{reference}" in:title'}), token)
            match = next((issue for issue in search['items'] if issue['title'].startswith(f'[{reference}] ')), None)
            if match:
                issue_number = match['number']
            else:
                error = 'Awaiting GitHub confirmation. Review before allowing another create.'
        else:
            category = job.feedback.get_module_category_display()
            issue = github(f'/repos/{repo}/issues', token, {
                'title': f'[{reference}] {category}',
                'body': f'Bug report {job.feedback_id} is ready for staff triage in Campus Nexus. '
                        'Open the Operations feedback queue to view its details.',
            })
            issue_number = issue['number']
    except HTTPError as exc:
        error = f'GitHub HTTP {exc.code}'
        pending = reconcile or exc.code not in (400, 401, 403, 404, 422, 429)
    except (URLError, TimeoutError, ValueError, KeyError, OSError):
        error = 'GitHub response could not be confirmed.'
    BugIssueDelivery.objects.filter(pk=job.pk).update(
        issue_number=issue_number, awaiting_confirmation=pending and issue_number is None, last_error=error,
    )


class Command(BaseCommand):
    help = 'Sync pending bug reports to a private GitHub triage repository.'

    def handle(self, *args, **options):
        repo = os.getenv('NEXUS_GITHUB_TRIAGE_REPO', '')
        namespace = os.getenv('NEXUS_GITHUB_REPORT_NAMESPACE', '')
        if not re.fullmatch(r'[\w.-]+/[\w.-]+', repo) or not re.fullmatch(r'[A-Za-z0-9-]{3,30}', namespace):
            raise CommandError('Set NEXUS_GITHUB_TRIAGE_REPO and a deployment-specific NEXUS_GITHUB_REPORT_NAMESPACE.')
        jobs = list(BugIssueDelivery.objects.filter(
            issue_number__isnull=True, next_attempt_at__lte=timezone.now(),
        ).order_by('next_attempt_at').values_list('pk', flat=True)[:25])
        if not jobs:
            return
        try:
            token = installation_token(repo)
            repository = github(f'/repos/{repo}', token)
        except (URLError, ValueError, KeyError, OSError, TypeError) as exc:
            raise CommandError('GitHub App authorization or repository lookup failed.') from exc
        if repository.get('visibility') != 'private' or repository.get('has_issues') is not True:
            raise CommandError('Select a private GitHub repository with Issues enabled.')
        for job_id in jobs:
            deliver(job_id, repo, token, namespace)
