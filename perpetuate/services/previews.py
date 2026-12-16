"""Bounded, cached preview images. Original files are never streamed here."""

import os
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile, SpooledTemporaryFile
from threading import Lock

import pypdfium2 as pdfium
from django.conf import settings
from PIL import Image, ImageOps

_PREVIEW_EDGE = 1120
_PDF_LOCK = Lock()


def _render_pdf(source):
    # PDFium calls must be serialized within a process.
    with _PDF_LOCK, SpooledTemporaryFile(max_size=4 * 1024 * 1024) as seekable:
        shutil.copyfileobj(source, seekable)
        seekable.seek(0)
        with pdfium.PdfDocument(seekable) as document:
            page = document[0]
            try:
                bitmap = page.render(scale=min(2, _PREVIEW_EDGE / max(page.get_size())))
                try:
                    return bitmap.to_pil().copy()
                finally:
                    bitmap.close()
            finally:
                page.close()


def open_preview(stored_file):
    # Local cache is outside the protected attachment namespace.
    cache_dir = Path(settings.MEDIA_ROOT) / '.perpetuate-previews'
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / f'{stored_file.pk}-{stored_file.sha256}-v1.webp'
    try:
        return target.open('rb')
    except FileNotFoundError:
        pass

    with stored_file.file.open('rb') as source:
        if stored_file.extension == 'pdf':
            preview = _render_pdf(source)
        else:
            with Image.open(source) as original:
                preview = ImageOps.exif_transpose(original).convert('RGB')
    with preview:
        preview.thumbnail((_PREVIEW_EDGE, _PREVIEW_EDGE), Image.Resampling.LANCZOS)
        tmp = None
        try:
            with NamedTemporaryFile(dir=cache_dir, delete=False) as output:
                tmp = output.name
                preview.save(output, format='WEBP', quality=87, method=4)
            os.replace(tmp, target)
        finally:
            if tmp and os.path.exists(tmp):
                os.unlink(tmp)
    return target.open('rb')
