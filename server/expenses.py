from datetime import date
import base64
import binascii
from flask import request, jsonify, abort, Response
from access import allowed


def install(c):
    c.execute("""
        CREATE TABLE IF NOT EXISTS expenses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            number TEXT UNIQUE,
            work INTEGER NOT NULL REFERENCES works(id),
            owner TEXT NOT NULL REFERENCES users(name),
            category TEXT NOT NULL CHECK(
                category IN ('parking','material','other')
            ),
            day TEXT NOT NULL,
            supplier TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL,
            total_cents INTEGER NOT NULL CHECK(total_cents > 0),
            vat_cents INTEGER NOT NULL CHECK(
                vat_cents >= 0 AND vat_cents <= total_cents
            ),
            status TEXT NOT NULL DEFAULT 'draft' CHECK(
                status IN ('draft','submitted','approved',
                           'rejected','paid')
            ),
            receipt BLOB,
            receipt_type TEXT,
            review_note TEXT,
            reviewed_by TEXT,
            paid_day TEXT,
            payment_reference TEXT,
            revision INTEGER NOT NULL DEFAULT 1,
            created TEXT DEFAULT CURRENT_TIMESTAMP,
            updated TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    c.execute("""
        CREATE INDEX IF NOT EXISTS expenses_work_status
        ON expenses(work,status)
    """)
    c.execute("""
        CREATE INDEX IF NOT EXISTS expenses_owner
        ON expenses(owner)
    """)


def audit(c, actor, action):
    c.execute(
        'INSERT INTO audit(actor,action) VALUES(?,?)',
        (actor, action)
    )


def register(app, db, auth, payload):

    def check_project(c, u, work):
        if type(work) is not int:
            abort(400)
        if not c.execute(
            'SELECT 1 FROM works WHERE id=?', (work,)
        ).fetchone():
            abort(404)
        if u['role'] == 'uitvoerder':
            if not allowed(c, u['name'], work):
                abort(403)

    def get_record(c, u, ident):
        row = c.execute(
            'SELECT * FROM expenses WHERE id=?', (ident,)
        ).fetchone()
        if not row:
            abort(404)
        if u['role'] == 'uitvoerder':
            if row['owner'] != u['name']:
                abort(403)
            check_project(c, u, row['work'])
        return row

    def revision(row, data):
        if type(data.get('revision')) is not int:
            abort(400)
        if row['revision'] != data['revision']:
            abort(409)

    def clean(data):
        category = data.get('category')
        if category not in ('parking','material','other'):
            abort(400)

        try:
            day = date.fromisoformat(data.get('day'))
            if day > date.today():
                abort(400)
        except (ValueError, TypeError):
            abort(400)

        total = data.get('total_cents')
        vat = data.get('vat_cents', 0)

        if type(total) is not int or not 0 < total <= 10000000:
            abort(400)
        if type(vat) is not int or not 0 <= vat <= total:
            abort(400)

        supplier = data.get('supplier', '')
        description = data.get('description', '')

        if not isinstance(supplier, str) or len(supplier) > 250:
            abort(400)
        if not isinstance(description, str):
            abort(400)
        if not description.strip() or len(description) > 2000:
            abort(400)

        return (
            category, day.isoformat(), supplier.strip(),
            description.strip(), total, vat
        )

    @app.get('/expenses')
    def expenses_read():
        u = auth('directie','administratie','uitvoerder')
        sql = """
            SELECT e.id,e.number,e.work,w.name AS project,
                   e.owner,e.category,e.day,e.supplier,
                   e.description,e.total_cents,e.vat_cents,
                   e.status,e.review_note,e.reviewed_by,
                   e.paid_day,e.payment_reference,e.revision,
                   e.receipt IS NOT NULL AS has_receipt
            FROM expenses e
            JOIN works w ON w.id=e.work
        """
        args = ()
        if u['role'] == 'uitvoerder':
            sql += """
                WHERE e.owner=? AND EXISTS(
                    SELECT 1 FROM work_access a
                    WHERE a.name=e.owner AND a.work=e.work
                )
            """
            args = (u['name'],)
        with db() as c:
            return jsonify([
                dict(r) for r in c.execute(
                    sql + ' ORDER BY e.id DESC', args
                )
            ])

    @app.post('/expenses/ocr')
    def expenses_ocr():
        import subprocess
        from receipt_ocr import recognize_receipt
        u = auth('directie','uitvoerder')
        d = payload()
        with db() as c:
            check_project(c, u, d.get('work'))
        try:
            raw = base64.b64decode(d.get('data',''), validate=True)
            return jsonify(recognize_receipt(raw, d.get('mime')))
        except (ValueError, TypeError, binascii.Error):
            abort(400)
        except (RuntimeError, OSError, subprocess.SubprocessError):
            return jsonify(error='Bonherkenning niet beschikbaar; vul handmatig in.'), 503

    @app.post('/expenses/save')
    def expenses_save():
        u = auth('directie','uitvoerder')
        d = payload()
        values = clean(d)

        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            check_project(c, u, d.get('work'))

            if d.get('id') is None:
                cur = c.execute("""
                    INSERT INTO expenses(
                        work,owner,category,day,supplier,
                        description,total_cents,vat_cents
                    ) VALUES(?,?,?,?,?,?,?,?)
                """, (d['work'],u['name'],*values))

                ident = cur.lastrowid
                number = f'D-{date.today().year}-{ident:06d}'
                c.execute(
                    'UPDATE expenses SET number=? WHERE id=?',
                    (number,ident)
                )
            else:
                ident = d['id']
                old = get_record(c,u,ident)
                revision(old,d)

                if old['status'] not in ('draft','rejected'):
                    abort(409)

                c.execute("""
                    UPDATE expenses
                    SET work=?,category=?,day=?,supplier=?,
                        description=?,total_cents=?,vat_cents=?,
                        status='draft',revision=revision+1,
                        updated=CURRENT_TIMESTAMP
                    WHERE id=?
                """, (d['work'],*values,ident))

            audit(c,u['name'],f'declaratie opgeslagen {ident}')
            row = c.execute(
                'SELECT id,number,revision FROM expenses WHERE id=?',
                (ident,)
            ).fetchone()

            return jsonify(dict(row))

    @app.post('/expenses/<int:ident>/receipt')
    def expenses_receipt_write(ident):
        u = auth('directie','uitvoerder')
        d = payload()

        mime = d.get('mime')
        if mime not in (
            'image/jpeg','image/png','application/pdf'
        ):
            abort(400)

        try:
            raw = base64.b64decode(
                d.get('data',''), validate=True
            )
        except (ValueError, TypeError, binascii.Error):
            abort(400)

        if not raw or len(raw) > 1400000:
            abort(400)

        signatures = {
            'image/jpeg': b'\xff\xd8\xff',
            'image/png': b'\x89PNG\r\n\x1a\n',
            'application/pdf': b'%PDF-'
        }

        if not raw.startswith(signatures[mime]):
            abort(400)

        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            old = get_record(c,u,ident)
            revision(old,d)

            if old['status'] not in ('draft','rejected'):
                abort(409)

            if c.execute(
                'SELECT 1 FROM expenses WHERE receipt=? AND id<>? LIMIT 1',
                (raw,ident)
            ).fetchone():
                return jsonify(error='Deze bon is al geregistreerd.'), 409

            c.execute("""
                UPDATE expenses SET receipt=?,receipt_type=?,
                    revision=revision+1,updated=CURRENT_TIMESTAMP
                WHERE id=?
            """,(raw,mime,ident))

            audit(c,u['name'],f'declaratiebon toegevoegd {ident}')

        return jsonify(ok=True,revision=old['revision']+1)

    @app.get('/expenses/<int:ident>/receipt')
    def expenses_receipt_read(ident):
        u = auth('directie','administratie','uitvoerder')
        with db() as c:
            row = get_record(c,u,ident)
            if not row['receipt']:
                abort(404)

            extension = {
                'image/jpeg':'jpg',
                'image/png':'png',
                'application/pdf':'pdf'
            }[row['receipt_type']]

            return Response(
                row['receipt'],
                mimetype=row['receipt_type'],
                headers={
                    'Content-Disposition':
                        f'attachment; filename="bon-{ident}.{extension}"',
                    'X-Content-Type-Options':'nosniff',
                    'Cache-Control':'no-store'
                }
            )

    @app.post('/expenses/<int:ident>/submit')
    def expenses_submit(ident):
        u = auth('directie','uitvoerder')
        d = payload()

        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            row = get_record(c,u,ident)
            revision(row,d)

            if row['status'] not in ('draft','rejected'):
                abort(409)
            if not row['receipt']:
                abort(400)

            c.execute("""
                UPDATE expenses SET status='submitted',
                    revision=revision+1,updated=CURRENT_TIMESTAMP
                WHERE id=?
            """,(ident,))

            audit(c,u['name'],f'declaratie ingediend {ident}')

        return jsonify(ok=True)

    @app.post('/expenses/<int:ident>/review')
    def expenses_review(ident):
        u = auth('directie')
        d = payload()

        status = d.get('status')
        note = d.get('note','')

        if status not in ('approved','rejected'):
            abort(400)
        if not isinstance(note,str) or len(note)>2000:
            abort(400)
        if status == 'rejected' and not note.strip():
            abort(400)

        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            row = get_record(c,u,ident)
            revision(row,d)

            if row['status'] != 'submitted':
                abort(409)
            if row['owner'] == u['name']:
                abort(403)

            c.execute("""
                UPDATE expenses SET status=?,review_note=?,
                    reviewed_by=?,revision=revision+1,
                    updated=CURRENT_TIMESTAMP WHERE id=?
            """,(status,note,u['name'],ident))

            audit(
                c,u['name'],
                f'declaratie {status} {ident}: {note}'
            )

        return jsonify(ok=True)

    @app.post('/expenses/<int:ident>/paid')
    def expenses_paid(ident):
        u = auth('directie','administratie')
        d = payload()

        reference = d.get('reference','')
        if not isinstance(reference,str):
            abort(400)
        if not reference.strip() or len(reference)>250:
            abort(400)

        try:
            day = date.fromisoformat(d.get('day'))
            if day > date.today():
                abort(400)
        except (ValueError,TypeError):
            abort(400)

        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            row = get_record(c,u,ident)
            revision(row,d)

            if row['status'] != 'approved':
                abort(409)
            if day.isoformat() < row['day']:
                abort(400)

            c.execute("""
                UPDATE expenses SET status='paid',paid_day=?,
                    payment_reference=?,revision=revision+1,
                    updated=CURRENT_TIMESTAMP WHERE id=?
            """,(day.isoformat(),reference.strip(),ident))

            audit(c,u['name'],f'declaratie betaald {ident}')

        return jsonify(ok=True)

    @app.get('/expenses/totals')
    def expenses_totals():
        auth('directie','administratie')

        with db() as c:
            return jsonify([
                dict(r) for r in c.execute("""
                    SELECT e.work,w.name AS project,
                        COUNT(*) AS count,
                        SUM(e.total_cents) AS total_cents,
                        SUM(e.total_cents-e.vat_cents) AS net_cents,
                        SUM(e.vat_cents) AS vat_cents,
                        SUM(CASE WHEN e.status='approved'
                            THEN e.total_cents ELSE 0 END)
                            AS open_cents
                    FROM expenses e
                    JOIN works w ON w.id=e.work
                    WHERE e.status IN ('approved','paid')
                    GROUP BY e.work,w.name
                """)
            ])
