"""Local receipt recognition; suggestions only, never financial mutations."""
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from datetime import date

# Prefer explicit invoice totals to generic totals. Never infer tax from a rate.
_AMOUNT = re.compile(r"(?<![\d.,-])(\d+(?:\.\d{3})*,\d{2})(?![\d.,])")
_LABEL = re.compile(
    r"(?P<gross>\b(?:te\s+betalen|eindtotaal|factuurtotaal|"
    r"(?:totaal(?:bedrag)?|bedrag|factuurbedrag)\s+(?:incl(?:usief)?\.?\s*(?:b\.?t\.?w\.?)|factuur)|"
    r"totaalbedrag(?!\s+excl)|incl(?:usief)?\.?\s*(?:b\.?t\.?w\.?))\b)"
    r"|(?P<net>\b(?:subtotaal|(?:totaal(?:bedrag)?|bedrag)\s+excl(?:usief)?\.?\s*(?:b\.?t\.?w\.?)|"
    r"excl(?:usief)?\.?\s*(?:b\.?t\.?w\.?))\b)"
    r"|(?P<vat>\b(?:totaal\s+b\.?t\.?w\.?|b\.?t\.?w\.?\s*(?:totaal|[- ]?bedrag)|omzetbelasting)\b)"
    r"|(?P<tax_column>\bb\.?t\.?w\.?\b(?:\s+\d{1,2}(?:[.,]\d+)?\s*%)?)",
    re.I,
)

def _amounts(line):
    return [int(m[1].replace(".", "").replace(",", "")) for m in _AMOUNT.finditer(line)]

def extract_fields(text):
    raw_lines = [s.rstrip() for s in text.splitlines() if s.strip()]
    lines = [s.strip() for s in raw_lines]
    # A heavily right-indented first text block can be the recipient of a
    # hybrid PDF whose issuer is printed in an image. Do not treat it as seller.
    supplier = ""
    if raw_lines and len(raw_lines[0]) - len(raw_lines[0].lstrip()) < 16:
        for line in lines[:8]:
            if re.search(r"\b(?:factuur|invoice|bon|receipt|klant|debiteur)\b", line, re.I) or re.match(r"\d|(?:www\.|https?:)", line, re.I):
                break
            if re.search(r"\b(?:b\.?\s*v\.?|n\.?\s*v\.?|v\.?\s*o\.?\s*f\.?|ltd|gmbh)\b", line, re.I):
                supplier = line[:250]
                break
        if not supplier and not re.search(r"\b(?:factuur|invoice|bon|receipt|klant|debiteur)\b", lines[0], re.I):
            supplier = lines[0][:250]
    result = {"supplier": supplier, "review_required": True}
    dates = []
    gross = []
    generic = []
    vat = []
    tax_rows = []
    net_totals = []
    tax_bases = []
    paid_totals = []
    for index, line in enumerate(lines):
        match = re.search(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](20\d{2})\b", line)
        if match:
            try:
                d = date(int(match[3]), int(match[2]), int(match[1]))
                if d <= date.today():
                    dates.append((bool(re.search(r"\bfactuurdatum\b", line, re.I)), d.isoformat()))
            except ValueError:
                pass

        # Explicit VAT-base rows (e.g. 21.00 % BTW over base tax) carry
        # two different monetary values. Only use the stated tax, not a rate guess.
        tax_detail = re.search(r"^\d{1,2}(?:[.,]\d+)?\s*%\s*(?:b\.?t\.?w\.?|vat)\s*(?:over|on)\b", line, re.I)
        if tax_detail:
            detail = _amounts(line[tax_detail.end():])
            if len(detail) == 2:
                tax_bases.append((detail[0], detail[1]))
            continue
        paid = re.search(r"\b(?:reeds betaald|totaal betaald|paid in full)\b", line, re.I)
        if paid:
            amounts = _amounts(line[paid.end():])
            if len(amounts) == 1:
                paid_totals.append(amounts[0])

        # A totals table can put headings on one line and values on the next.
        labels = list(_LABEL.finditer(line))
        values = _amounts(line)
        if len(labels) >= 2 and not values and index + 1 < len(lines):
            next_line = lines[index + 1]
            next_values = _amounts(next_line)
            if len(next_values) == len(labels) and not re.search(r"[A-Za-z%]", next_line):
                for label, amount in zip(labels, next_values):
                    if label.lastgroup == "gross":
                        gross.append(amount)
                    elif label.lastgroup in ("vat", "tax_column"):
                        vat.append(amount)
                    elif label.lastgroup == "net":
                        net_totals.append(amount)
            continue

        for i, label in enumerate(labels):
            following = labels[i + 1].start() if i + 1 < len(labels) else len(line)
            candidates = _amounts(line[label.end():following])
            if not candidates and len(labels) == 1 and not values and index + 1 < len(lines):
                next_line = lines[index + 1]
                if re.fullmatch(r"[\s€:]*\d+(?:\.\d{3})*,\d{2}\s*", next_line):
                    candidates = _amounts(next_line)
            if len(candidates) != 1:
                continue
            if label.lastgroup == "gross":
                gross.append(candidates[0])
            elif label.lastgroup == "vat":
                vat.append(candidates[0])
            elif label.lastgroup == "net" and re.search(r"excl", label.group(), re.I):
                net_totals.append(candidates[0])
            elif label.lastgroup == "tax_column" and label.start() == 0:
                tax_rows.append(candidates[0])

        if re.fullmatch(r"totaal\s*[:€]?\s*(?:EUR\s*)?€?\s*\d+(?:\.\d{3})*,\d{2}", line, re.I):
            generic.extend(values)
    if dates:
        result["day"] = next((day for preferred, day in dates if preferred), dates[0][1])
    # Reconcile a stated net total with explicit VAT amounts. Multiple
    # rates are accepted only if their bases add up to the net total.
    net = net_totals[0] if net_totals and len(set(net_totals)) == 1 else None
    taxes = vat or tax_rows
    tax = taxes[0] if taxes and len(set(taxes)) == 1 and (vat or len(tax_rows) == 1) else None
    if tax_bases and net is not None and sum(base for base, _ in tax_bases) == net:
        detailed_tax = sum(amount for _, amount in tax_bases)
        if not taxes or tax == detailed_tax:
            tax = detailed_tax
        else:
            tax = None
    totals = gross or generic
    if net is not None and tax is not None:
        calculated = net + tax
        if not totals and (not paid_totals or all(amount <= calculated for amount in paid_totals)):
            totals = [calculated]
        elif totals and all(amount == calculated or amount + sum(set(paid_totals)) == calculated for amount in totals):
            totals = [calculated]
    if len(set(totals)) == 1 and 0 < totals[0] <= 10000000:
        result["total_cents"] = totals[0]
    if tax is not None and 0 <= tax <= result.get("total_cents", -1):
        if net is None or net + tax == result["total_cents"]:
            result["vat_cents"] = tax
    return result

def recognize_receipt(data, mime):
    if not data or len(data) > 1400000:
        raise ValueError("Ongeldige bongrootte.")
    signatures = {"image/jpeg": b"\xff\xd8\xff", "image/png": b"\x89PNG\r\n\x1a\n", "application/pdf": b"%PDF-"}
    if mime not in signatures or not data.startswith(signatures[mime]):
        raise ValueError("Ongeldig bonbestand.")
    with tempfile.TemporaryDirectory(prefix="ftd-ocr-") as directory:
        source = Path(directory) / "receipt"
        source.write_bytes(data)
        native = {}
        if mime == "application/pdf" and shutil.which("pdftotext"):
            try:
                extracted = subprocess.run(
                    ["pdftotext", "-f", "1", "-l", "5", "-layout", str(source), "-"],
                    check=True, timeout=10, capture_output=True,
                )
                native = extract_fields(extracted.stdout.decode("utf-8", errors="replace"))
                if all(key in native for key in ("day", "total_cents", "vat_cents")) and native.get("supplier"):
                    return native
            except (subprocess.SubprocessError, OSError):
                pass
        if not shutil.which("tesseract"):
            if native.get("supplier") or native.get("total_cents"):
                return native
            raise RuntimeError("OCR is nog niet beschikbaar op deze server.")
        if mime == "application/pdf":
            if not shutil.which("pdftoppm"):
                raise RuntimeError("PDF-herkenning is niet beschikbaar.")
            target = Path(directory) / "page"
            subprocess.run(["pdftoppm", "-f", "1", "-l", "1", "-scale-to", "2200", "-png", "-singlefile", str(source), str(target)], check=True, timeout=15, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            source = target.with_suffix(".png")
        output = subprocess.run(["tesseract", str(source), "stdout", "-l", "nld+eng", "--psm", "6"], check=True, timeout=25, capture_output=True)
        scanned = extract_fields(output.stdout.decode("utf-8", errors="replace"))
        if native:
            # Never combine conflicting recognized totals or tax amounts.
            for key in ("supplier", "day"):
                if not native.get(key) and scanned.get(key):
                    native[key] = scanned[key]
            if "total_cents" not in native and "vat_cents" not in native:
                for key in ("total_cents", "vat_cents"):
                    if key in scanned:
                        native[key] = scanned[key]
            elif native.get("total_cents") == scanned.get("total_cents") and "vat_cents" in scanned:
                native.setdefault("vat_cents", scanned["vat_cents"])
            return native
        return scanned
