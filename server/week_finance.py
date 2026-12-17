"""Read-only FTD week statement: the existing opslagtarief is the all-in FTD buy rate."""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from planning_year import valid_week
from rate_levels import cents


def install(c):
    # Existing approved_hour_costs freezes the all-in rate. The original buy
    # rate has not been frozen historically; never invent a historical value.
    c.execute("""CREATE TABLE IF NOT EXISTS approved_hour_costs(
        hour_id INTEGER PRIMARY KEY REFERENCES hours(id) ON DELETE CASCADE,
        rate_cents INTEGER NOT NULL, approved_by TEXT NOT NULL,
        approved_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
    c.execute("""CREATE TABLE IF NOT EXISTS approved_hour_original_costs(
        hour_id INTEGER PRIMARY KEY REFERENCES hours(id) ON DELETE CASCADE,
        rate_cents INTEGER NOT NULL CHECK(rate_cents>=0))""")


def freeze_original(c, hour_id):
    c.execute('DELETE FROM approved_hour_original_costs WHERE hour_id=?', (hour_id,))
    row = c.execute("""SELECT p.inkoop FROM hours h JOIN people p ON p.id=h.person
                       WHERE h.id=?""", (hour_id,)).fetchone()
    rate = rate_cents(row[0]) if row else None
    if rate is not None:
        c.execute('INSERT INTO approved_hour_original_costs VALUES(?,?)', (hour_id, rate))


def rate_cents(value):
    try:
        return cents(value) if value is not None else None
    except ValueError:
        return None


def amount(hours, rate):
    if rate is None:
        return None
    return int((Decimal(str(hours))*rate).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def totals(hours, expenses):
    # Round each booked day/employee/project line once; totals always sum the
    # displayed line amounts. Expense amounts are the original receipts incl. VAT.
    active = [e for e in expenses if e['status'] != 'rejected']
    def sum_rate(key):
        return None if any(h[key] is None for h in hours) else sum(h[key] for h in hours)
    buy = sum_rate('buy_cents')
    all_in = sum_rate('all_in_cents')
    claims = sum(e['total_cents'] for e in active)
    return dict(hours=float(sum((Decimal(str(h['hours'])) for h in hours), Decimal(0))),
                buy_cents=buy, markup_cents=sum_rate('markup_cents'),
                all_in_cents=all_in, expense_cents=claims,
                expense_vat_cents=sum(e['vat_cents'] for e in active),
                total_cents=all_in+claims if all_in is not None else None,
                missing_buy_hours=float(sum((Decimal(str(h['hours'])) for h in hours if h['buy_cents'] is None), Decimal(0))),
                missing_all_in_hours=float(sum((Decimal(str(h['hours'])) for h in hours if h['all_in_cents'] is None), Decimal(0))))


def buckets(hours, expenses):
    approved_hours = [h for h in hours if h['status'] == 'approved']
    pending_hours = [h for h in hours if h['status'] != 'approved']
    approved_expenses = [e for e in expenses if e['status'] in ('approved','paid')]
    pending_expenses = [e for e in expenses if e['status'] in ('draft','submitted')]
    return dict(registered=totals(hours, expenses),
                approved=totals(approved_hours, approved_expenses),
                pending=totals(pending_hours, pending_expenses))


def statement(c, user, year, week):
    if not valid_week(year, week):
        raise ValueError('Ongeldige ISO-week')
    start = date.fromisocalendar(year, week, 1).isoformat()
    end = date.fromisocalendar(year, week, 7).isoformat()
    supervisor = user['role'] == 'uitvoerder'
    name = user['name']
    scope_sql = """EXISTS(SELECT 1 FROM work_access a WHERE a.name=? AND a.work=h.work)
        AND (EXISTS(SELECT 1 FROM employee_scope s WHERE s.name=? AND s.mode='all')
             OR EXISTS(SELECT 1 FROM employee_scope_members m JOIN employee_scope s ON s.name=m.name
                       WHERE m.name=? AND s.mode='selected' AND m.person=h.person))"""
    query = """SELECT h.id,h.day,h.hours,h.status,h.person,p.name AS employee,
                      h.work,w.name AS project,p.inkoop,p.verkoop,
                      o.rate_cents AS frozen_buy,a.rate_cents AS frozen_all_in
               FROM hours h JOIN people p ON p.id=h.person JOIN works w ON w.id=h.work
               LEFT JOIN approved_hour_original_costs o ON o.hour_id=h.id
               LEFT JOIN approved_hour_costs a ON a.hour_id=h.id
               WHERE h.day BETWEEN ? AND ? AND h.hours>0"""
    params = [start,end]
    if supervisor:
        # Match /hours ownership, project access and employee scope exactly.
        query += ' AND h.owner=? AND '+scope_sql
        params += [name,name,name,name]
    hours = []
    for row in c.execute(query+' ORDER BY w.name,p.name,h.day,h.id',params):
        approved = row['status'] == 'approved'
        buy = row['frozen_buy'] if approved else rate_cents(row['inkoop'])
        all_in = row['frozen_all_in'] if approved else rate_cents(row['verkoop'])
        # Existing approval logic only freezes strictly positive all-in rates.
        if all_in is not None and all_in <= 0:
            all_in = None
        buy_amount, all_in_amount = amount(row['hours'],buy), amount(row['hours'],all_in)
        hours.append({**{k:row[k] for k in ('id','day','hours','status','person','employee','work','project')},
                      'buy_rate_cents':buy, 'all_in_rate_cents':all_in,
                      'markup_rate_cents':all_in-buy if all_in is not None and buy is not None else None,
                      'buy_cents':buy_amount, 'all_in_cents':all_in_amount,
                      'markup_cents':all_in_amount-buy_amount if all_in_amount is not None and buy_amount is not None else None})

    sql = """SELECT e.id,e.number,e.day,e.work,w.name AS project,e.category,e.description,
                    e.total_cents,e.vat_cents,e.status,e.receipt IS NOT NULL AS has_receipt
             FROM expenses e JOIN works w ON w.id=e.work WHERE e.day BETWEEN ? AND ?"""
    params = [start,end]
    if supervisor:
        sql += """ AND e.owner=? AND EXISTS(
                     SELECT 1 FROM work_access a WHERE a.name=? AND a.work=e.work)"""
        params += [name,name]
    expenses = [dict(r) for r in c.execute(sql+' ORDER BY w.name,e.day,e.id',params)]

    # Show current rates for the employees actually booked or scheduled on
    # accessible works this week (even before their first hour is entered).
    sql = """SELECT DISTINCT p.id AS person,p.name AS employee,p.inkoop,p.verkoop
             FROM assignments h JOIN people p ON p.id=h.person
             WHERE h.day BETWEEN ? AND ? AND h.planned>0"""
    params = [start,end]
    if supervisor:
        sql += ' AND '+scope_sql
        params += [name,name,name]
    rates = {r['person']:dict(r) for r in c.execute(sql,params)}
    for h in hours:
        if h['person'] not in rates:
            r=c.execute('SELECT id AS person,name AS employee,inkoop,verkoop FROM people WHERE id=?',(h['person'],)).fetchone()
            rates[h['person']]=dict(r)
    current_rates = []
    for row in sorted(rates.values(),key=lambda r:r['employee'].casefold()):
        buy,all_in=rate_cents(row['inkoop']),rate_cents(row['verkoop'])
        if all_in is not None and all_in <= 0:
            all_in=None
        current_rates.append(dict(person=row['person'],employee=row['employee'],buy_rate_cents=buy,
                                  all_in_rate_cents=all_in,
                                  markup_rate_cents=all_in-buy if buy is not None and all_in is not None else None))

    projects = []
    for work,project in sorted({(x['work'],x['project']) for x in hours+expenses},key=lambda x:x[1].casefold()):
        hh=[h for h in hours if h['work']==work]
        ee=[e for e in expenses if e['work']==work]
        projects.append(dict(work=work,project=project,**buckets(hh,ee)))
    employees = []
    for person,employee in sorted({(h['person'],h['employee']) for h in hours},key=lambda x:x[1].casefold()):
        employees.append(dict(person=person,employee=employee,
                              **buckets([h for h in hours if h['person']==person],[])))
    lock=c.execute('SELECT status FROM week_locks WHERE year=? AND week=?',(year,week)).fetchone()
    closed=bool(lock and lock[0]=='closed')
    summary=buckets(hours,expenses)
    pending=any(h['status']!='approved' for h in hours) or any(e['status'] in ('draft','submitted') for e in expenses)
    return dict(year=year,week=week,start=start,end=end,closed=closed,
                complete=closed and not pending and summary['registered']['total_cents'] is not None,
                **summary,projects=projects,employees=employees,hour_lines=hours,
                expenses=expenses,current_rates=current_rates)
