"""Verification of an uploaded signed, scanned resolution PDF against the approved resolution (spec 8.6).

Every page must carry its own readable QR code with the approved resolution code, the saved total
page count and its own page number, and the pages must be in printed order. This establishes that
the pages carry the expected identifiers; it does not verify signatures or the rest of the page.
"""
import json
import logging

import pypdfium2 as pdfium
import zxingcpp

from .documents import QR_VERSION

log = logging.getLogger(__name__)

MSG = {
    "multiple": "Select one PDF containing all resolution pages.",
    "type": "Only PDF files are accepted.",
    "size": "The PDF must not exceed 20 MB.",
    "unreadable_pdf": "The PDF could not be read. Please select a readable PDF.",
    "pages": "The PDF has missing or duplicate resolution pages. Upload every required page exactly once.",
    "qr": "A QR code could not be read. Upload a clearer scan with the QR code visible on every page.",
    "mismatch": "This file does not match the approved resolution. Upload the signed, scanned copy of this resolution with the correct QR codes.",
    "order": "The resolution pages are out of order. Arrange them in printed order and upload the PDF again.",
    "service": "Document could not be uploaded or verified. Please try again.",
}

RENDER_DPI = (200, 300)  # second, sharper pass only for pages where the first finds nothing
MAX_PAGES = 60


class VerificationError(Exception):
    def __init__(self, key, detail=""):
        super().__init__(MSG[key])
        self.key, self.detail = key, detail


def looks_like_pdf(head: bytes) -> bool:
    return b"%PDF-" in head[:1024]


def _payloads(image):
    found = []
    for r in zxingcpp.read_barcodes(image, formats=zxingcpp.BarcodeFormat.QRCode):
        try:
            d = json.loads(r.text)
        except (ValueError, TypeError):
            continue
        if isinstance(d, dict) and {"v", "rc", "p", "n"} <= d.keys():
            found.append(d)
    return found


def page_payloads(pdf: pdfium.PdfDocument):
    out = []
    for i in range(len(pdf)):
        page = pdf[i]
        found = []
        for dpi in RENDER_DPI:
            found = _payloads(page.render(scale=dpi / 72, grayscale=True).to_pil())
            if found:
                break
        out.append(found)
        page.close()
    return out


def verify(data: bytes, code: str, total: int):
    """Returns the page count when the document matches; raises VerificationError otherwise."""
    if not looks_like_pdf(data):
        raise VerificationError("type")
    try:
        pdf = pdfium.PdfDocument(data)
        n_pages = len(pdf)
    except Exception as e:  # pdfium raises PdfiumError for damaged or encrypted files
        raise VerificationError("unreadable_pdf", str(e))
    try:
        if n_pages == 0:
            raise VerificationError("unreadable_pdf")
        if n_pages > MAX_PAGES:
            raise VerificationError("pages", f"{n_pages} pages")
        found = page_payloads(pdf)
    finally:
        pdf.close()

    numbers = []
    for i, items in enumerate(found, 1):
        if not items:
            raise VerificationError("qr", f"page {i}: no QR code")
        distinct = {json.dumps(d, sort_keys=True) for d in items}
        if len(distinct) > 1:
            raise VerificationError("mismatch", f"page {i}: more than one resolution QR code")
        d = items[0]
        if d.get("v") != QR_VERSION or d.get("rc") != code or d.get("n") != total or not isinstance(d.get("p"), int):
            raise VerificationError("mismatch", f"page {i}: {d}")
        numbers.append(d["p"])

    if n_pages != total or sorted(numbers) != list(range(1, total + 1)):
        raise VerificationError("pages", f"pages found {numbers}, expected 1..{total}")
    if numbers != list(range(1, total + 1)):
        raise VerificationError("order", f"order {numbers}")
    return n_pages
