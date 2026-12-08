"""Issue a simple manually entered invoice, without a contract dependency."""
import json
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

def amount_cents(value):
    if isinstance(value, bool):
        raise ValueError("Ongeldig bedrag")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError("Ongeldig bedrag")
    if not number.is_finite() or number < 0 or number > Decimal("999999999"):
        raise ValueError("Ongeldig bedrag")
    return int((number * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))

def line_amount(line):
    cents = amount_cents(line.get("amount"))
    keys = ("quantity", "unit", "rate")
    if not any(k in line for k in keys):
        return {"amount_cents": cents}
    if not all(k in line for k in keys):
        raise ValueError("Onvolledige factuurregel")
    unit = line["unit"]
    if not isinstance(unit, str) or not unit.strip() or len(unit)>32:
        raise ValueError("Ongeldige eenheid")
    try:
        quantity = Decimal(str(line["quantity"]))
        rate = Decimal(str(line["rate"]))
    except (InvalidOperation, ValueError):
        raise ValueError("Ongeldig aantal of tarief")
    if not quantity.is_finite() or not rate.is_finite() or not 0 < quantity <= 1000000 or not 0 <= rate <= 999999999:
        raise ValueError("Ongeldig aantal of tarief")
    if amount_cents(quantity * rate) != cents:
        raise ValueError("Regelbedrag wijkt af")
    return {"amount_cents": cents, "quantity": str(quantity), "unit": unit.strip(), "rate": str(rate)}

def issue_manual(c, data, actor):
    """Caller owns BEGIN IMMEDIATE and rollback/commit."""
    if not c.in_transaction:
        raise RuntimeError("Transactie vereist")
    if not actor or not actor.strip():
        raise ValueError("Gebruiker ontbreekt")
    customer = data.get("customer")
    if not isinstance(customer, str) or not customer.strip() or len(customer)>500:
        raise ValueError("Klant ontbreekt")
    work = data.get("work")
    if type(work) is not int or not c.execute("SELECT 1 FROM works WHERE id=?", (work,)).fetchone():
        raise ValueError("Selecteer een bestaand werk")
    lines = data.get("lines")
    if not isinstance(lines, list) or not 1 <= len(lines) <= 100:
        raise ValueError("Factuurregels ontbreken")
    vat = data.get("vat", "21")
    if vat not in ("0", "9", "21", "verlegd"):
        raise ValueError("Ongeldige btw")
    term = data.get("term", 30)
    g_percent = data.get("g_percent", 0)
    if type(term) is not int or not 1 <= term <= 365 or type(g_percent) is not int or not 0 <= g_percent <= 100:
        raise ValueError("Ongeldige betaalinstellingen")
    clean = []
    for line in lines:
        if not isinstance(line, dict):
            raise ValueError("Ongeldige factuurregel")
        description = line.get("description")
        if not isinstance(description, str) or not description.strip() or len(description)>1000:
            raise ValueError("Omschrijving ontbreekt")
        clean.append({"description": description.strip(), **line_amount(line)})
    net = sum(x["amount_cents"] for x in clean)
    vat_cents = 0 if vat == "verlegd" else int((Decimal(net)*Decimal(vat)/100).quantize(Decimal("1"),rounding=ROUND_HALF_UP))
    g_cents = int((Decimal(net)*Decimal(g_percent)/100).quantize(Decimal("1"),rounding=ROUND_HALF_UP))
    total = net + vat_cents
    sequence = c.execute("SELECT COALESCE(MAX(id),0)+1 FROM invoices").fetchone()[0]
    number = f"{date.today().year}{sequence:03d}"
    invoice_type = data.get("type", "overig")
    if invoice_type not in ("regie", "termijn", "overig"):
        raise ValueError("Ongeldig factuurtype")
    snapshot = {"number":number,"customer":customer.strip(),"week":None,"kind":invoice_type,
                "lines":clean,"net_cents":net,"vat_cents":vat_cents,"total_cents":total,
                "g_cents":g_cents,"regular_cents":total-g_cents,"vat_regime":vat,"term":term}
    settings = c.execute("SELECT * FROM billing_settings WHERE work=?", (work,)).fetchone()
    if settings:
        snapshot.update({key: settings[key] for key in ("invoice_address", "invoice_postcode", "invoice_city", "invoice_contact", "invoice_email") if key in settings.keys()})
    c.execute("INSERT INTO invoices(number,work,issued,actor,snapshot) VALUES(?,?,?,?,?)",
              (number,work,str(date.today()),actor,json.dumps(snapshot,ensure_ascii=False)))
    c.execute("INSERT INTO audit(actor,action) VALUES(?,?)",(actor,"handmatige factuur "+number))
    return snapshot
