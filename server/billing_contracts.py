"""Contract and billing-schedule foundation for FTD.

This module does not issue invoices. Existing approved-hours invoices remain
unchanged; invoice allocation is added only after explicit acceptance tests.
"""
from decimal import Decimal, ROUND_HALF_UP

MODES = ("regie", "aanneemsom", "gemengd")
KINDS = ("termijn", "meerwerk")

def money_cents(value):
    amount = Decimal(str(value))
    if not amount.is_finite() or amount < 0:
        raise ValueError("Bedrag moet positief of nul zijn")
    return int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))

def validate_schedule(terms):
    """Validate an agreed payment schedule, using integer basis points."""
    if not isinstance(terms, list) or not terms:
        raise ValueError("Termijnen ontbreken")
    for term in terms:
        bp = term["basis_points"]
        if not isinstance(bp, int) or isinstance(bp, bool) or bp <= 0:
            raise ValueError("Elke termijn moet een positief percentage hebben")
    if sum(t["basis_points"] for t in terms) != 10000:
        raise ValueError("Termijnen moeten samen 100% bedragen")
    return True

def allocate_fixed_price(total_cents, terms):
    validate_schedule(terms)
    if not isinstance(total_cents, int) or total_cents < 0:
        raise ValueError("Ongeldige aanneemsom")
    amounts = [total_cents * t["basis_points"] // 10000 for t in terms]
    amounts[-1] += total_cents - sum(amounts)
    return amounts

def init_contract_billing(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS billing_contracts (
        id INTEGER PRIMARY KEY,
        work INTEGER NOT NULL UNIQUE REFERENCES works(id),
        mode TEXT NOT NULL CHECK(mode IN ('regie','aanneemsom','gemengd')),
        fixed_price_cents INTEGER NOT NULL DEFAULT 0 CHECK(fixed_price_cents>=0),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS billing_milestones (
        id INTEGER PRIMARY KEY,
        contract_id INTEGER NOT NULL REFERENCES billing_contracts(id),
        sequence INTEGER NOT NULL CHECK(sequence>0),
        label TEXT NOT NULL,
        basis_points INTEGER NOT NULL CHECK(basis_points BETWEEN 1 AND 10000),
        status TEXT NOT NULL DEFAULT 'planned'
          CHECK(status IN ('planned','ready','invoiced')),
        UNIQUE(contract_id,sequence)
    );
    CREATE TABLE IF NOT EXISTS billing_issued_items (
        id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL CHECK(kind IN ('termijn','meerwerk')),
        source_id INTEGER NOT NULL,
        work INTEGER NOT NULL REFERENCES works(id),
        amount_cents INTEGER NOT NULL CHECK(amount_cents>=0),
        snapshot TEXT NOT NULL,
        issued_by TEXT NOT NULL,
        issued_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(kind,source_id)
    );
    CREATE TABLE IF NOT EXISTS billing_change_orders (
        id INTEGER PRIMARY KEY,
        contract_id INTEGER NOT NULL REFERENCES billing_contracts(id),
        description TEXT NOT NULL,
        amount_cents INTEGER NOT NULL CHECK(amount_cents>=0),
        status TEXT NOT NULL DEFAULT 'draft'
          CHECK(status IN ('draft','approved','invoiced')),
        approved_by TEXT,
        approved_at TEXT,
        CHECK(status='draft' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL))
    );
    """)


    contract_columns={
        r[1] for r in c.execute(
            'PRAGMA table_info(billing_contracts)'
        )
    }
    if 'archived' not in contract_columns:
        c.execute(
            'ALTER TABLE billing_contracts '
            'ADD COLUMN archived INTEGER NOT NULL DEFAULT 0 '
            'CHECK(archived IN (0,1))'
        )

    columns={
        r[1] for r in c.execute(
            'PRAGMA table_info(billing_change_orders)'
        )
    }
    if 'archived' not in columns:
        c.execute(
            'ALTER TABLE billing_change_orders '
            'ADD COLUMN archived INTEGER NOT NULL DEFAULT 0 '
            'CHECK(archived IN (0,1))'
        )

    c.execute('''
        CREATE TRIGGER IF NOT EXISTS protect_archived_change_update
        BEFORE UPDATE ON billing_change_orders
        WHEN OLD.archived=1 AND (
            NEW.archived<>0
            OR NEW.status<>OLD.status
            OR NEW.description<>OLD.description
            OR NEW.amount_cents<>OLD.amount_cents
            OR NEW.contract_id<>OLD.contract_id
        )
        BEGIN
            SELECT RAISE(ABORT,'Meerwerk is gearchiveerd');
        END
    ''')

    c.execute('''
        CREATE TRIGGER IF NOT EXISTS protect_archived_change_delete
        BEFORE DELETE ON billing_change_orders
        WHEN OLD.archived=1
        BEGIN
            SELECT RAISE(ABORT,'Activeer eerst het meerwerk');
        END
    ''')

    for table,kind in (
        ('billing_milestones','termijn'),
        ('billing_change_orders','meerwerk'),
    ):
        for operation in ('UPDATE','DELETE'):
            trigger=f'protect_{table}_{operation.lower()}'
            c.execute(f'''
                CREATE TRIGGER IF NOT EXISTS {trigger}
                BEFORE {operation} ON {table}
                WHEN OLD.status='invoiced'
                BEGIN
                    SELECT RAISE(
                        ABORT,'Gefactureerde regel is vergrendeld'
                    );
                END
            ''')

    c.execute('''
        CREATE TRIGGER IF NOT EXISTS protect_issued_contract_delete
        BEFORE DELETE ON billing_contracts
        WHEN EXISTS (
            SELECT 1 FROM billing_issued_items
            WHERE work=OLD.work
        )
        BEGIN
            SELECT RAISE(
                ABORT,'Contract heeft financiële historie'
            );
        END
    ''')


def issue_milestone(c, milestone_id, actor):
    """Atomically reserve a ready installment and store an immutable billing record."""
    row=c.execute("""SELECT m.id,m.contract_id,m.sequence,m.label,m.basis_points,
        m.status,k.work,k.fixed_price_cents
        FROM billing_milestones m JOIN billing_contracts k ON k.id=m.contract_id
        WHERE m.id=?""",(milestone_id,)).fetchone()
    if row is None:
        raise ValueError("Termijn bestaat niet")
    if row["status"]!="ready":
        raise RuntimeError("Termijn is niet vrijgegeven of al gefactureerd")
    terms=[dict(r) for r in c.execute(
        "SELECT id,basis_points FROM billing_milestones WHERE contract_id=? ORDER BY sequence",
        (row["contract_id"],))]
    amounts=allocate_fixed_price(row["fixed_price_cents"],terms)
    index=next(i for i,t in enumerate(terms) if t["id"]==milestone_id)
    amount=amounts[index]
    c.execute("""CREATE TABLE IF NOT EXISTS billing_issued_items (
        id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('termijn','meerwerk')),
        source_id INTEGER NOT NULL, work INTEGER NOT NULL,
        amount_cents INTEGER NOT NULL CHECK(amount_cents>=0),
        snapshot TEXT NOT NULL, issued_by TEXT NOT NULL,
        issued_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(kind,source_id))""")
    import json
    snapshot=json.dumps({"kind":"termijn","contract_id":row["contract_id"],
        "sequence":row["sequence"],"label":row["label"],"work":row["work"],
        "basis_points":row["basis_points"],"amount_cents":amount},sort_keys=True)
    c.execute("INSERT INTO billing_issued_items(kind,source_id,work,amount_cents,snapshot,issued_by) VALUES('termijn',?,?,?,?,?)",
        (milestone_id,row["work"],amount,snapshot,actor))
    changed=c.execute("UPDATE billing_milestones SET status='invoiced' WHERE id=? AND status='ready'",(milestone_id,))
    if changed.rowcount!=1:
        raise RuntimeError("Termijnstatus is gewijzigd")
    return json.loads(snapshot)

def issue_change_order(c, change_id, actor):
    """Reserve approved change order exactly once; caller owns transaction."""
    import json
    row=c.execute("""SELECT x.id,x.contract_id,x.description,x.amount_cents,
      x.status,k.work FROM billing_change_orders x
      JOIN billing_contracts k ON k.id=x.contract_id WHERE x.id=?""",
      (change_id,)).fetchone()
    if row is None:
        raise ValueError("Meerwerk bestaat niet")
    if row["status"]!="approved":
        raise RuntimeError("Meerwerk is niet goedgekeurd of al verwerkt")
    c.execute("""CREATE TABLE IF NOT EXISTS billing_issued_items (
        id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('termijn','meerwerk')),
        source_id INTEGER NOT NULL, work INTEGER NOT NULL,
        amount_cents INTEGER NOT NULL CHECK(amount_cents>=0),
        snapshot TEXT NOT NULL, issued_by TEXT NOT NULL,
        issued_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(kind,source_id))""")
    snapshot=json.dumps({"kind":"meerwerk","contract_id":row["contract_id"],
      "description":row["description"],"work":row["work"],
      "amount_cents":row["amount_cents"]},sort_keys=True)
    c.execute("""INSERT INTO billing_issued_items
      (kind,source_id,work,amount_cents,snapshot,issued_by)
      VALUES('meerwerk',?,?,?,?,?)""",
      (change_id,row["work"],row["amount_cents"],snapshot,actor))
    changed=c.execute("""UPDATE billing_change_orders SET status='invoiced'
      WHERE id=? AND status='approved'""",(change_id,))
    if changed.rowcount!=1:
        raise RuntimeError("Meerwerkstatus is gewijzigd")
    return json.loads(snapshot)
