"""
Validated multi-file ingestion, standardized filename labeling, SHA-256 deduplication,
and Google Drive URL validation for PERPETUATE.
"""

import hashlib
import mimetypes
import os
from urllib.parse import urlparse

from django.core.files.base import File
from django.db.models import F
from django.utils.text import slugify

from accounts.utils import (
    _detect_magic_signature,
    _inspect_zip_archive,
    validate_filename_extensions,
)
from perpetuate.models import ResourceAttachment, StoredFile

PERPETUATE_ALLOWED_EXTS = ('png', 'jpg', 'jpeg', 'webp', 'pdf', 'txt', 'zip')
PERPETUATE_MAX_FILE_MB = 100
PERPETUATE_MAX_FILE_BYTES = PERPETUATE_MAX_FILE_MB * 1024 * 1024
PERPETUATE_MAX_FILES_PER_UPLOAD = 15
PERPETUATE_MAX_BATCH_MB = 250
PERPETUATE_MAX_BATCH_BYTES = PERPETUATE_MAX_BATCH_MB * 1024 * 1024
PERPETUATE_MAX_ZIP_UNCOMPRESSED_BYTES = 250 * 1024 * 1024
PERPETUATE_MAX_IMAGE_PIXELS = 48_000_000
PERPETUATE_MAX_IMAGE_DIM = 8192

ALLOWED_GDRIVE_HOSTS = ('drive.google.com', 'docs.google.com')


def validate_gdrive_url(url: str) -> tuple[bool, str, str]:
    """Validate that an external backup link targets official Google Drive / Docs over HTTPS."""
    cleaned = str(url or '').strip()
    if not cleaned:
        return True, '', ''
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != 'https':
        return False, 'Google Drive link must start with https://.', ''
    if parsed.username or parsed.password:
        return False, 'Invalid Google Drive URL format.', ''
    host = (parsed.hostname or '').lower()
    if host not in ALLOWED_GDRIVE_HOSTS:
        return False, 'External links must point to drive.google.com or docs.google.com.', ''
    if not parsed.path or parsed.path == '/':
        return False, 'Please provide the specific Google Drive file or folder URL.', ''
    return True, '', cleaned


def validate_perpetuate_file(file_obj) -> tuple[bool, str, str]:
    """
    Validate a single uploaded resource file up to 100 MB:
    - Multi-extension & allowed-extension check (png, jpg, jpeg, webp, pdf, txt, zip)
    - Magic bytes & MIME match
    - Pillow decompression bomb check (bounded at 48MP / 8192px)
    - PDF header check
    - UTF-8 / disguised-binary check for TXT
    - ZIP archive zipbomb, symlink, path traversal & nested-archive check
    Returns (is_valid, error_message, extension).
    """
    if not file_obj:
        return False, 'Empty file submission.', ''

    pos = file_obj.tell() if hasattr(file_obj, 'tell') else 0
    file_size = getattr(file_obj, 'size', None)
    if file_size is None:
        file_obj.seek(0, 2)
        file_size = file_obj.tell()
        file_obj.seek(pos)

    if file_size <= 0:
        return False, 'Uploaded file is empty (0 bytes).', ''
    if file_size > PERPETUATE_MAX_FILE_BYTES:
        return False, f"File exceeds the maximum allowed size of {PERPETUATE_MAX_FILE_MB} MB per file.", ''

    name = getattr(file_obj, 'name', '')
    ext_valid, ext_err, ext = validate_filename_extensions(name, PERPETUATE_ALLOWED_EXTS)
    if not ext_valid:
        return False, ext_err, ''

    file_obj.seek(pos)
    header = file_obj.read(1024)
    file_obj.seek(pos)

    if ext in ('png', 'jpg', 'jpeg', 'webp'):
        header_lower = header.lower()
        if b'<?php' in header_lower or b'<script' in header_lower or b'<svg' in header_lower:
            return False, 'Uploaded image contains disallowed embedded script markers.', ''
        expected_formats = {'png': 'png', 'jpg': 'jpeg', 'jpeg': 'jpeg', 'webp': 'webp'}
        from PIL import Image
        prev_max = Image.MAX_IMAGE_PIXELS
        try:
            Image.MAX_IMAGE_PIXELS = PERPETUATE_MAX_IMAGE_PIXELS
            file_obj.seek(pos)
            with Image.open(file_obj) as img:
                img.verify()
                img_format = (img.format or '').lower()
                if img_format != expected_formats[ext]:
                    return (
                        False,
                        f"Uploaded file content '{img_format or 'unknown'}' does not match '.{ext}'.",
                        '',
                    )
                w, h = img.size
                if w > PERPETUATE_MAX_IMAGE_DIM or h > PERPETUATE_MAX_IMAGE_DIM:
                    return (
                        False,
                        f"Image dimensions ({w}x{h}) exceed {PERPETUATE_MAX_IMAGE_DIM}x{PERPETUATE_MAX_IMAGE_DIM}px.",
                        '',
                    )
        except Exception as exc:
            err_str = str(exc)
            if 'DecompressionBomb' in err_str or 'DecompressionBombError' in type(exc).__name__:
                return False, 'Image rejected: excessive pixel dimensions (decompression bomb guard).', ''
            return False, f'Uploaded image is corrupted or invalid: {err_str}', ''
        finally:
            Image.MAX_IMAGE_PIXELS = prev_max
            file_obj.seek(pos)

    elif ext == 'pdf':
        if not header.startswith(b'%PDF-'):
            return False, 'Invalid PDF file: missing %PDF- header.', ''

    elif ext == 'txt':
        disguised = _detect_magic_signature(header, include_non_archive=True)
        if disguised:
            return False, f'Invalid text file: disguised {disguised} detected.', ''
        file_obj.seek(pos)
        content = file_obj.read(min(file_size, 2 * 1024 * 1024))
        file_obj.seek(pos)
        if b'\x00' in content:
            return False, 'Invalid text file: binary null bytes are not permitted.', ''
        try:
            content.decode('utf-8')
        except UnicodeDecodeError:
            return False, 'Invalid text file: file must be valid UTF-8 text.', ''

    elif ext == 'zip':
        zip_valid, zip_err, _ = _inspect_zip_archive(
            file_obj, pos, file_size, max_uncompressed_bytes=PERPETUATE_MAX_ZIP_UNCOMPRESSED_BYTES
        )
        if not zip_valid:
            return False, zip_err, ''

    file_obj.seek(pos)
    return True, '', ext


def validate_perpetuate_file_batch(files: list) -> tuple[bool, str, list[tuple[object, str]]]:
    """Validate multiple attachments together against count and aggregate payload caps."""
    if len(files) > PERPETUATE_MAX_FILES_PER_UPLOAD:
        return False, f'You can upload at most {PERPETUATE_MAX_FILES_PER_UPLOAD} files in a single submission.', []

    total_bytes = 0
    validated: list[tuple[object, str]] = []
    for fobj in files:
        pos = fobj.tell() if hasattr(fobj, 'tell') else 0
        fsize = getattr(fobj, 'size', None)
        if fsize is None:
            fobj.seek(0, 2)
            fsize = fobj.tell()
            fobj.seek(pos)
        total_bytes += fsize
        if total_bytes > PERPETUATE_MAX_BATCH_BYTES:
            return (
                False,
                f'Combined attachment size exceeds the {PERPETUATE_MAX_BATCH_MB} MB per-submission limit. '
                'For larger bundles, please attach a Google Drive link instead.',
                [],
            )
        ok, err, ext = validate_perpetuate_file(fobj)
        if not ok:
            fname = os.path.basename(str(getattr(fobj, 'name', 'file')))
            return False, f'{fname}: {err}', []
        validated.append((fobj, ext))

    return True, '', validated


def compute_streaming_sha256(file_obj) -> tuple[str, int]:
    """Compute SHA-256 hex digest and byte length using constant-memory 64 KB chunks."""
    pos = file_obj.tell() if hasattr(file_obj, 'tell') else 0
    file_obj.seek(pos)
    hasher = hashlib.sha256()
    total_bytes = 0
    while True:
        chunk = file_obj.read(65536)
        if not chunk:
            break
        hasher.update(chunk)
        total_bytes += len(chunk)
    file_obj.seek(pos)
    return hasher.hexdigest(), total_bytes


def _semester_ordinal(sem: int) -> str:
    suffix = {1: 'st', 2: 'nd', 3: 'rd'}.get(sem, 'th')
    return f'{sem}{suffix}-Sem'


def build_standardized_filename(
    *,
    subject_code: str,
    subject_title: str,
    contribution_type: str,
    exam_type: str,
    branch: str,
    semester: int | None,
    is_elective: bool,
    is_miscellaneous: bool,
    academic_year_label: str,
    page_index: int,
    total_pages: int,
    ext: str,
) -> str:
    """
    Generate consistent archive filenames matching the repository's LORE convention,
    e.g. `4th-Sem-CSE_MidSem_CST253_theory-of-computation_p01.png`
    or `Elective_EndSem_MATEL01_applied-statistics_p01.png`.
    """
    if is_miscellaneous:
        scope_part = 'Misc'
    elif is_elective:
        scope_part = 'Elective' if branch == 'ALL' else f'Elective-{branch}'
    elif semester:
        scope_part = f'{_semester_ordinal(int(semester))}-{branch}'
    else:
        scope_part = branch or 'ALL'

    exam_labels = {
        'MIDSEM': 'MidSem',
        'ENDSEM': 'EndSem',
        'QUIZ': 'Quiz',
        'OTHER': {
            'PYQ': 'PYQ',
            'NOTES': 'Notes',
            'REFERENCE': 'Ref',
            'EXTRA': 'Extra',
        }.get(contribution_type, 'Resource'),
    }
    kind_part = exam_labels.get(exam_type, 'Resource')
    subj_slug = slugify(subject_title)[:48] or 'subject'
    year_slug = slugify(academic_year_label)[:12]
    parts = [scope_part, kind_part, subject_code, subj_slug]
    if year_slug:
        parts.append(year_slug)
    if total_pages > 1:
        parts.append(f'p{page_index:02d}')
    return f"{'_'.join(parts)}.{ext.lower()}"


def store_or_reuse_file(file_obj, ext: str, using: str = 'default') -> tuple[StoredFile, bool]:
    """
    Persist file blob once keyed by SHA-256. If an identical SHA-256 blob already exists,
    reuse it without writing duplicate bytes to disk and return (stored_file, True).
    """
    digest, byte_size = compute_streaming_sha256(file_obj)
    existing = StoredFile.objects.using(using).filter(sha256=digest).first()
    if existing is not None:
        StoredFile.objects.using(using).filter(pk=existing.pk).update(dedupe_hits=F('dedupe_hits') + 1)
        existing.refresh_from_db(using=using)
        return existing, True

    mime_type, _ = mimetypes.guess_type(f'file.{ext}')
    content_type = getattr(file_obj, 'content_type', '') or mime_type or 'application/octet-stream'

    pos = file_obj.tell() if hasattr(file_obj, 'tell') else 0
    file_obj.seek(pos)
    django_file = File(file_obj, name=f'{digest[:24]}.{ext}')
    stored = StoredFile(
        sha256=digest,
        file=django_file,
        byte_size=byte_size,
        extension=ext.lower(),
        mime_type=content_type[:120],
    )
    stored.save(using=using)
    file_obj.seek(pos)
    return stored, False


def attach_validated_files_to_resource(
    *,
    resource,
    validated_files: list[tuple[object, str]],
    using: str = 'default',
) -> tuple[int, int]:
    """Store (or SHA-256 deduplicate) all uploaded files and bind standardized ResourceAttachments."""
    total_pages = len(validated_files)
    attached_count = 0
    deduped_count = 0

    for idx, (fobj, ext) in enumerate(validated_files, start=1):
        orig_name = os.path.basename(str(getattr(fobj, 'name', f'upload_{idx}.{ext}')))[:250]
        std_name = build_standardized_filename(
            subject_code=resource.subject.code,
            subject_title=resource.subject.title,
            contribution_type=resource.contribution_type,
            exam_type=resource.exam_type,
            branch=resource.branch,
            semester=resource.semester,
            is_elective=resource.is_elective,
            is_miscellaneous=resource.is_miscellaneous,
            academic_year_label=resource.academic_year_label,
            page_index=idx,
            total_pages=total_pages,
            ext=ext,
        )
        stored, was_deduped = store_or_reuse_file(fobj, ext=ext, using=using)
        att = ResourceAttachment(
            resource=resource,
            stored_file=stored,
            display_order=idx,
            original_filename=orig_name,
            standardized_filename=std_name,
        )
        att.save(using=using)
        attached_count += 1
        if was_deduped:
            deduped_count += 1

    return attached_count, deduped_count
