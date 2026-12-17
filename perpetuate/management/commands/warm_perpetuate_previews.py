"""Prepare cached preview images before public traffic arrives."""

import pypdfium2 as pdfium
from django.core.management.base import BaseCommand
from PIL import Image

from perpetuate.models import StoredFile
from perpetuate.services.previews import open_preview


class Command(BaseCommand):
    help = 'Generate preview images for public archive samples.'

    def handle(self, *args, **options):
        files = StoredFile.objects.filter(
            attachments__resource__is_public_sample=True,
            attachments__resource__status='ACTIVE',
            extension__in=('png', 'jpg', 'jpeg', 'webp', 'pdf'),
        ).distinct()
        ready = failed = 0
        for stored_file in files.iterator():
            try:
                with open_preview(stored_file):
                    ready += 1
            except (OSError, ValueError, IndexError, Image.DecompressionBombError, pdfium.PdfiumError):
                failed += 1
                self.stderr.write(f'Could not prepare stored file {stored_file.pk}.')
        self.stdout.write(f'{ready} preview files ready. {failed} failed.')
