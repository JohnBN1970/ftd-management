"""Local receipt recognition; suggestions only, never financial mutations."""
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from datetime import date

def extract_fields(text):
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    result = {"supplier": lines[0][:250] if lines else "", "review_required": True}
    for line in lines:
        match = re.search(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](20\d{2})\b", line)
        if match and "day" not in result:
            try:
                d = date(int(match[3]), int(match[2]), int(match[1]))
                if d <= date.today():
                    result["day"] = d.isoformat()
            except ValueError:
                pass
        amounts = re.findall(r"(?<!\d)(\d+(?:\.\d{3})*,\d{2})(?!\d)", line)
        if not amounts:
            continue
        cents = int(amounts[-1].replace(".", "").replace(",", ""))
        if re.search(r"\b(?:te betalen|eindtotaal|totaal)\b", line, re.I) and not re.search(r"subtotaal|excl|btw|korting", line, re.I):
            if 0 < cents <= 10000000:
                result["total_cents"] = cents
        if re.search(r"\b(?:totaal btw|btw totaal|btw-bedrag)\b", line, re.I):
            result["vat_cents"] = cents
    if result.get("vat_cents", 0) > result.get("total_cents", 0):
        result.pop("vat_cents", None)
    return result

def recognize_receipt(data, mime):
    if not data or len(data) > 1400000:
        raise ValueError("Ongeldige bongrootte.")
    signatures = {"image/jpeg": b"\xff\xd8\xff", "image/png": b"\x89PNG\r\n\x1a\n", "application/pdf": b"%PDF-"}
    if mime not in signatures or not data.startswith(signatures[mime]):
        raise ValueError("Ongeldig bonbestand.")
    if not shutil.which("tesseract"):
        raise RuntimeError("OCR is nog niet beschikbaar op deze server.")
    with tempfile.TemporaryDirectory(prefix="ftd-ocr-") as directory:
        source = Path(directory) / "receipt"
        source.write_bytes(data)
        if mime == "application/pdf":
            if not shutil.which("pdftoppm"):
                raise RuntimeError("PDF-herkenning is niet beschikbaar.")
            target = Path(directory) / "page"
            subprocess.run(["pdftoppm", "-f", "1", "-l", "1", "-scale-to", "2200", "-png", "-singlefile", str(source), str(target)], check=True, timeout=15, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            source = target.with_suffix(".png")
        output = subprocess.run(["tesseract", str(source), "stdout", "-l", "nld+eng", "--psm", "6"], check=True, timeout=25, capture_output=True)
        return extract_fields(output.stdout.decode("utf-8", errors="replace"))
