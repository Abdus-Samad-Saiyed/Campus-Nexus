"""Build bounded offline exports from already-authorized archive attachments."""

import shutil
import zlib
from tempfile import SpooledTemporaryFile
from zipfile import ZIP_STORED, ZipFile

from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DictionaryObject, EncodedStreamObject, NameObject, NumberObject

MAX_RESOURCES = 12
MAX_FILES = 40
MAX_BYTES = 100 * 1024 * 1024
MAX_PDF_PAGES = 120
MAX_PDF_IMAGE_PIXELS = 80_000_000


def _add_scan_page(writer, image):
    with ImageOps.exif_transpose(image) as upright, upright.convert('RGBA') as rgba:
        with Image.new('RGB', rgba.size, 'white') as rgb:
            rgb.paste(rgba, mask=rgba.getchannel('A'))
            scan = EncodedStreamObject()
            scan._data = zlib.compress(rgb.tobytes())
            scan.update({
                NameObject('/Type'): NameObject('/XObject'),
                NameObject('/Subtype'): NameObject('/Image'),
                NameObject('/Width'): NumberObject(rgb.width),
                NameObject('/Height'): NumberObject(rgb.height),
                NameObject('/ColorSpace'): NameObject('/DeviceRGB'),
                NameObject('/BitsPerComponent'): NumberObject(8),
                NameObject('/Filter'): NameObject('/FlateDecode'),
            })
            width, height = rgb.width * 0.4, rgb.height * 0.4
    page = writer.add_blank_page(width, height)
    page[NameObject('/Resources')] = DictionaryObject({
        NameObject('/XObject'): DictionaryObject({NameObject('/Scan'): writer._add_object(scan)}),
    })
    content = EncodedStreamObject()
    content._data = zlib.compress(f'q {width:.3f} 0 0 {height:.3f} 0 0 cm /Scan Do Q'.encode('ascii'))
    content[NameObject('/Filter')] = NameObject('/FlateDecode')
    page[NameObject('/Contents')] = writer._add_object(content)


def build_export(attachments, export_format):
    result = SpooledTemporaryFile(max_size=8 * 1024 * 1024)
    try:
        if export_format == 'zip':
            with ZipFile(result, 'w', compression=ZIP_STORED) as archive:
                for index, attachment in enumerate(attachments, start=1):
                    filename = attachment.standardized_filename.replace('\\', '/').split('/')[-1]
                    with attachment.stored_file.file.open('rb') as source:
                        with archive.open(f'{index:02d}-{filename}', 'w') as entry:
                            shutil.copyfileobj(source, entry)
        else:
            writer = PdfWriter()
            pixels = 0
            try:
                for attachment in attachments:
                    with attachment.stored_file.file.open('rb') as source:
                        if attachment.is_pdf:
                            reader = PdfReader(source)
                            if reader.is_encrypted:
                                raise ValueError('An encrypted PDF cannot be combined. Choose ZIP instead.')
                            if len(writer.pages) + len(reader.pages) > MAX_PDF_PAGES:
                                raise ValueError('This selection has too many pages for one PDF.')
                            for page in reader.pages:
                                writer.add_page(page, excluded_keys=('/Annots', '/AA'))
                        else:
                            with Image.open(source) as image:
                                pixels += image.width * image.height
                                if pixels > MAX_PDF_IMAGE_PIXELS or len(writer.pages) >= MAX_PDF_PAGES:
                                    raise ValueError('This selection is too large for one PDF.')
                                _add_scan_page(writer, image)
                writer.write(result)
            finally:
                writer.close()
        result.seek(0)
        return result
    except Exception:
        result.close()
        raise
