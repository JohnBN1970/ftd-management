"""Create real FTD invoices from reserved contract billing items.

The caller must begin an IMMEDIATE transaction. Existing hours invoices are unchanged.
"""
import json
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

def issue_reserved(c, kind, source_id, actor):
    if kind not in ("termijn", "meerwerk") or type(source_id) is not int or source_id <= 0:
        raise ValueError("Ongeldige factuurbron")
    row=c.execute("""SELECT id,work,amount_cents,snapshot FROM billing_issued_items
                     WHERE kind=? AND source_id=?""",(kind,source_id)).fetchone()
    if row is None:
        raise ValueError("Factuurbron niet gevonden")
    settings=c.execute("SELECT * FROM billing_settings WHERE work=?",(row["work"],)).fetchone()
    if settings is None:
        raise ValueError("Factuurinstellingen ontbreken")
    if c.execute("SELECT 1 FROM billing_invoice_links WHERE item_id=?",(row["id"],)).fetchone():
        raise RuntimeError("Factuurbron reeds gefactureerd")
    source=json.loads(row["snapshot"])
    if not actor or not str(actor).strip():
        raise ValueError("Factuuruitgever ontbreekt")
    g_percent = Decimal(str(settings["g_percent"]))
    if not g_percent.is_finite() or not 0 <= g_percent <= 100:
        raise ValueError("Ongeldig G-rekeningpercentage")
    if settings["vat"] != "verlegd":
        vat_percent = Decimal(str(settings["vat"]))
        if not vat_percent.is_finite() or not 0 <= vat_percent <= 100:
            raise ValueError("Ongeldig btw-percentage")
    net=row["amount_cents"]
    vat=0 if settings["vat"]=="verlegd" else int(
        (Decimal(net)*vat_percent/Decimal(100)).quantize(
            Decimal("1"),rounding=ROUND_HALF_UP))
    g=int((Decimal(net)*g_percent/Decimal(100)).quantize(
        Decimal("1"),rounding=ROUND_HALF_UP))
    total=net+vat
    seq=c.execute("SELECT COALESCE(MAX(id),0)+1 FROM invoices").fetchone()[0]
    number=f"{date.today().year}{seq:03d}"
    snapshot=dict(number=number,customer=settings["customer"],week=None,
        kind=kind,source=source,
        lines=[dict(description=source.get("label",source.get("description","")),
                    amount_cents=net)],net_cents=net,vat_cents=vat,total_cents=total,
        g_cents=g,regular_cents=total-g,vat_regime=settings["vat"],term=settings["term"])
    snapshot.update({
        key:settings[key]
        for key in (
            "invoice_address","invoice_postcode",
            "invoice_city","invoice_contact","invoice_email"
        )
        if key in settings.keys()
    })
    cur=c.execute("""INSERT INTO invoices(number,work,issued,actor,snapshot)
                     VALUES(?,?,?,?,?)""",
                  (number,row["work"],str(date.today()),actor,json.dumps(snapshot)))
    c.execute("INSERT INTO billing_invoice_links(item_id,invoice_id) VALUES(?,?)",
              (row["id"],cur.lastrowid))
    c.execute("INSERT INTO audit(actor,action) VALUES(?,?)",(actor,"contractfactuur "+number))
    return snapshot

def init_invoice_links(c):
    c.execute("""CREATE TABLE IF NOT EXISTS billing_invoice_links(
        item_id INTEGER PRIMARY KEY REFERENCES billing_issued_items(id),
        invoice_id INTEGER NOT NULL UNIQUE REFERENCES invoices(id))""")
