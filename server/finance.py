import json
from datetime import date,timedelta

def init_finance(c):
 c.execute('CREATE TABLE IF NOT EXISTS approved_hour_costs(hour_id INTEGER PRIMARY KEY REFERENCES hours(id) ON DELETE CASCADE, rate_cents INTEGER NOT NULL, approved_by TEXT NOT NULL, approved_at TEXT DEFAULT CURRENT_TIMESTAMP)')
 c.execute('''CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY, invoice_id INTEGER NOT NULL REFERENCES invoices(id), reference TEXT NOT NULL UNIQUE, day TEXT NOT NULL, amount_cents INTEGER NOT NULL CHECK(amount_cents>0), account TEXT NOT NULL CHECK(account IN ('regular','g')), actor TEXT NOT NULL)''')

def init_credits(c):
 c.execute("""CREATE TABLE IF NOT EXISTS invoice_credits(
  original_id INTEGER PRIMARY KEY REFERENCES invoices(id),
  credit_id INTEGER NOT NULL UNIQUE REFERENCES invoices(id),
  replacement_draft_id INTEGER REFERENCES invoice_drafts(id) ON DELETE SET NULL,
  reason TEXT NOT NULL, actor TEXT NOT NULL)""")

def ledger(c,today=None):
 today=today or date.today(); out=[]
 credits={}
 if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='invoice_credits'").fetchone():
  for link in c.execute('SELECT original_id,credit_id FROM invoice_credits'):
   credits[link[0]]='gecrediteerd'; credits[link[1]]='creditnota'
 for r in c.execute('SELECT id,number,work,issued,snapshot FROM invoices ORDER BY id'):
  s=json.loads(r['snapshot']); due=date.fromisoformat(r['issued'])+timedelta(days=s['term']); paid=dict(c.execute('SELECT account,SUM(amount_cents) FROM payments WHERE invoice_id=? GROUP BY account',(r['id'],)).fetchall()); regular=s['regular_cents']-paid.get('regular',0); g=s['g_cents']-paid.get('g',0); balance=regular+g
  paid_total=sum(paid.values()); status=credits.get(r['id'])
  if status: regular=g=balance=0
  out.append(dict(number=r['number'],work=r['work'],customer=s['customer'],issued=r['issued'],due=str(due),net_cents=s['net_cents'],total_cents=s['total_cents'],paid_cents=paid_total,open_cents=balance,regular_open_cents=regular,g_open_cents=g,status=status or ('betaald' if not balance else 'vervallen' if due<today else 'open')))
 return out

def payment(c,number,reference,day,amount,account,actor):
 if type(amount) is not int or amount<=0 or account not in ('regular','g') or not isinstance(reference,str) or not reference.strip(): raise ValueError('Ongeldige betaling')
 day=date.fromisoformat(day)
 if day>date.today(): raise ValueError('Toekomstige betaling')
 c.execute('BEGIN IMMEDIATE')
 r=next((x for x in ledger(c) if x['number']==number),None)
 if not r or day<date.fromisoformat(r['issued']) or amount>r[account+'_open_cents']: raise ValueError('Betaling buiten openstaand saldo of datum')
 c.execute('INSERT INTO payments(invoice_id,reference,day,amount_cents,account,actor) SELECT id,?,?,?,?,? FROM invoices WHERE number=?',(reference.strip(),str(day),amount,account,actor,number)); c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,'betaling '+number))

def dashboard(c):
 rows=ledger(c); return {k:sum(r[k] for r in rows) for k in ('net_cents','total_cents','paid_cents','open_cents')} | {'overdue_cents':sum(r['open_cents'] for r in rows if r['status']=='vervallen'),'invoice_count':len(rows)}


def action_dashboard(c,today=None):
 today=today or date.today()
 rows=ledger(c,today)
 result={k:sum(r[k] for r in rows) for k in ('net_cents','total_cents','paid_cents','open_cents')} | {'invoice_count':len(rows)}
 result['overdue_cents']=sum(r['open_cents'] for r in rows if r['status']=='vervallen')
 result['overdue_count']=sum(r['status']=='vervallen' for r in rows)
 result['overdue_invoices']=[{k:r[k] for k in ('number','customer','due','open_cents')} for r in rows if r['status']=='vervallen']
 result['hours_status']={k:{'count':0,'hours':0} for k in ('open','submitted','approved')}
 for r in c.execute('SELECT status,COUNT(*) AS n,COALESCE(SUM(hours),0) AS h FROM hours GROUP BY status'):
  if r['status'] in result['hours_status']:
   result['hours_status'][r['status']]={'count':r['n'],'hours':r['h']}
 # Tasks must refer to the ISO week of the registrations, not the
 # currently selected planning year or the date of submission.
 tasks={}
 for r in c.execute("SELECT day,status,COUNT(*) AS n FROM hours WHERE status IN ('open','submitted') GROUP BY day,status"):
  year,week,_=date.fromisoformat(r['day']).isocalendar()
  key=(year,week,r['status'])
  tasks[key]=tasks.get(key,0)+r['n']
 result['hours_tasks']=[dict(year=y,week=w,status=status,count=count)
                        for (y,w,status),count in sorted(tasks.items(),reverse=True)]
 months=[]
 for offset in range(11,-1,-1):
  index=today.year*12+today.month-1-offset
  month=f'{index//12:04d}-{index%12+1:02d}'
  months.append({'month':month,'net_cents':sum(r['net_cents'] for r in rows if r['issued'].startswith(month))})
 result['months']=months
 result['due_receipts']=[{k:r[k] for k in ('number','due','open_cents','regular_open_cents','g_open_cents')} for r in rows if r['status']=='open']
 monday=today-timedelta(days=today.weekday())
 weeks=[]
 for offset in range(7,-1,-1):
  start=monday-timedelta(weeks=offset)
  end=start+timedelta(days=6)
  h=c.execute("SELECT COALESCE(SUM(hours),0),COALESCE(SUM(CASE WHEN status='approved' THEN hours ELSE 0 END),0) FROM hours WHERE day BETWEEN ? AND ?",(str(start),str(end))).fetchone()
  weeks.append({'week':start.isoformat(),'hours':h[0],'approved_hours':h[1]})
 result['weeks']=weeks
 return result


def planning_forecast(c,year,hours_per_week=40):
 c.execute('CREATE TABLE IF NOT EXISTS approved_hour_costs(hour_id INTEGER PRIMARY KEY REFERENCES hours(id) ON DELETE CASCADE, rate_cents INTEGER NOT NULL, approved_by TEXT NOT NULL, approved_at TEXT DEFAULT CURRENT_TIMESTAMP)')
 from rate_levels import customer_rates, init_work_sales_rates
 init_work_sales_rates(c)
 rates={r['year']:r['rate_cents'] for r in customer_rates(c)}
 rate=rates.get(year)
 plans={r['week']:r['n'] for r in c.execute('SELECT week,SUM(count) AS n FROM planning WHERE year=? GROUP BY week',(year,))}
 last=date(year,12,28).isocalendar().week
 periods=[]
 for first in range(1,last+1,2):
  end=min(first+1,last)
  hours=sum(plans.get(w,0)*hours_per_week for w in range(first,end+1))
  invoice=date.fromisocalendar(year,end,7)
  periods.append(dict(first=first,last=end,hours=hours,net_cents=0 if hours==0 else None,invoice_date=invoice.isoformat(),expected_date=None))
 for p in periods:
  p['planned_receipts']=[]
  p['missing_term_hours']=0
  p['missing_planned_rate_hours']=0
  p['project_rate_hours']=0
  p['legacy_rate_hours']=0
  planned_value=0
  for row in c.execute('SELECT p.work,SUM(p.count) AS n,b.term,r.rate_cents FROM planning p LEFT JOIN billing_settings b ON b.work=p.work LEFT JOIN work_sales_rates r ON r.work=p.work WHERE p.year=? AND p.week BETWEEN ? AND ? GROUP BY p.work,b.term,r.rate_cents',(year,p['first'],p['last'])):
   h=row['n']*hours_per_week
   if not h: continue
   effective=row['rate_cents'] if row['rate_cents'] is not None else rate
   value=round(h*effective) if effective is not None else None
   if value is None: p['missing_planned_rate_hours']+=h
   else:
    planned_value+=value
    p['project_rate_hours' if row['rate_cents'] is not None else 'legacy_rate_hours']+=h
   if row['term'] is None:
    p['missing_term_hours']+=h
    continue
   due=date.fromisoformat(p['invoice_date'])+timedelta(days=row['term'])
   p['planned_receipts'].append(dict(work=row['work'],due=due.isoformat(),net_cents=value))
  p['net_cents']=None if p['missing_planned_rate_hours'] else planned_value
  dates=sorted({r['due'] for r in p['planned_receipts']})
  p['expected_date']=', '.join(dates) if dates else None
  start=date.fromisocalendar(year,p['first'],1)
  end=date.fromisocalendar(year,p['last'],7)
  actual=c.execute("SELECT COALESCE(SUM(h.hours),0) AS hours, COALESCE(SUM(CASE WHEN h.status='approved' THEN h.hours ELSE 0 END),0) AS approved, COALESCE(SUM(CASE WHEN pe.verkoop IS NULL THEN h.hours ELSE 0 END),0) AS missing, COALESCE(SUM(h.hours*pe.verkoop*100),0) AS cost FROM hours h LEFT JOIN people pe ON pe.id=h.person WHERE h.day BETWEEN ? AND ?",(str(start),str(end))).fetchone()
  p['received_cents']=c.execute('SELECT COALESCE(SUM(amount_cents),0) FROM payments WHERE day BETWEEN ? AND ?',(str(start),str(end))).fetchone()[0]
  p['received_g_cents']=c.execute("SELECT COALESCE(SUM(amount_cents),0) FROM payments WHERE account='g' AND day BETWEEN ? AND ?",(str(start),str(end))).fetchone()[0]
  p['received_regular_cents']=p['received_cents']-p['received_g_cents']
  p['actual_hours']=actual['hours']
  historic=c.execute("SELECT COALESCE(SUM(h.hours*a.rate_cents),0) AS cost, COALESCE(SUM(CASE WHEN a.rate_cents IS NULL THEN h.hours ELSE 0 END),0) AS missing FROM hours h LEFT JOIN approved_hour_costs a ON a.hour_id=h.id WHERE h.status='approved' AND h.day BETWEEN ? AND ?",(str(start),str(end))).fetchone()
  p['approved_cost_cents']=round(historic['cost']) if not historic['missing'] else None
  p['approved_missing_cost_hours']=historic['missing']
  p['approved_hours']=actual['approved']
  sales=c.execute("""SELECT
   COALESCE(SUM(h.hours*CASE WHEN h.status='approved' THEN a.rate_cents ELSE COALESCE(w.rate_cents,r.rate_cents) END),0) AS value,
   COALESCE(SUM(CASE WHEN (CASE WHEN h.status='approved' THEN a.rate_cents ELSE COALESCE(w.rate_cents,r.rate_cents) END) IS NULL THEN h.hours ELSE 0 END),0) AS missing
   FROM hours h LEFT JOIN approved_hour_sales a ON a.hour_id=h.id
   LEFT JOIN employee_sales_rates r ON r.person=h.person LEFT JOIN work_sales_rates w ON w.work=h.work WHERE h.day BETWEEN ? AND ?""",(str(start),str(end))).fetchone()
  p['actual_sales_cents']=round(sales['value']) if not sales['missing'] else None
  p['actual_missing_sales_hours']=sales['missing']
  p['actual_cost_cents']=round(actual['cost']) if not actual['missing'] else None
  p['actual_margin_cents']=p['actual_sales_cents']-p['actual_cost_cents'] if p['actual_sales_cents'] is not None and p['actual_cost_cents'] is not None else None
 total=sum(p['hours'] for p in periods)
 return dict(year=year,rate_cents=rate,hours=total,fte=total/(44*hours_per_week),peak_fte=max(plans.values(),default=0),weekly_capacity=[{'week':w,'fte':plans.get(w,0)} for w in range(1,last+1)],periods=periods,working_weeks=44,hours_per_week=hours_per_week)


def hours_weekly_status(c,year):
 """ISO weeks, including historical records without a planning line."""
 last=date(year,12,28).isocalendar().week
 start,end=date.fromisocalendar(year,1,1),date.fromisocalendar(year,last,7)
 weeks=[dict(week=w,open=0,submitted=0,approved=0) for w in range(1,last+1)]
 for r in c.execute("SELECT day,status,SUM(hours) AS hours FROM hours WHERE day BETWEEN ? AND ? GROUP BY day,status",(str(start),str(end))):
  if r['status'] in ('open','submitted','approved'):
   weeks[date.fromisoformat(r['day']).isocalendar().week-1][r['status']]+=r['hours']
 return weeks


def work_progress(c,year,hours_per_week=40):
 start=date.fromisocalendar(year,1,1)
 end=date.fromisocalendar(year,date(year,12,28).isocalendar().week,7)
 rows={}
 for r in c.execute('SELECT work,week,SUM(count) AS n FROM planning WHERE year=? GROUP BY work,week',(year,)):
  rows.setdefault((r['work'],r['week']),[0,0,0])[0]=r['n']*hours_per_week
 for r in c.execute("SELECT work,day,SUM(hours) AS n,SUM(CASE WHEN status='approved' THEN hours ELSE 0 END) AS approved FROM hours WHERE day BETWEEN ? AND ? GROUP BY work,day",(str(start),str(end))):
  v=rows.setdefault((r['work'],date.fromisoformat(r['day']).isocalendar().week),[0,0,0])
  v[1]+=r['n'];v[2]+=r['approved']
 names=dict(c.execute('SELECT id,name FROM works'))
 return [dict(work=w,name=names.get(w,str(w)),week=k,planned=v[0],booked=v[1],approved=v[2]) for (w,k),v in sorted(rows.items())]


def dashboard_agenda(c, today=None):
    """Upcoming dated workforce assignments and unpaid invoice deadlines."""
    today = today or date.today()
    end = today + timedelta(days=13)
    rows = [dict(r, kind='planning') for r in c.execute("""
        SELECT a.day, w.name AS title, COUNT(DISTINCT a.person) AS people,
               SUM(a.planned) AS hours
        FROM assignments a JOIN works w ON w.id=a.work
        WHERE a.day BETWEEN ? AND ? AND a.planned>0
        GROUP BY a.day,w.id,w.name ORDER BY a.day,w.name
    """, (str(today), str(end)))]
    for r in ledger(c, today):
        if r['open_cents'] and str(today) <= r['due'] <= str(end):
            rows.append(dict(day=r['due'], kind='invoice',
                             title=r['number']+' · '+r['customer'],
                             open_cents=r['open_cents']))
    return sorted(rows, key=lambda r: (r['day'], r['kind'], r['title']))


def dashboard_financial_year(c, year, today=None):
    """Calendar-year invoiced revenue and known direct costs; not net profit."""
    today = today or date.today()
    start, end = f'{year}-01-01', min(f'{year}-12-31', today.isoformat())
    revenue = sum(r['net_cents'] for r in ledger(c, today)
                  if start <= r['issued'] <= end)
    labor = c.execute("""
        SELECT COALESCE(SUM(CASE WHEN h.status='approved'
                   THEN h.hours*a.rate_cents ELSE 0 END),0) AS cost,
               COALESCE(SUM(CASE WHEN h.status='approved' AND a.rate_cents IS NULL
                   THEN h.hours ELSE 0 END),0) AS missing,
               COALESCE(SUM(CASE WHEN h.status!='approved'
                   THEN h.hours ELSE 0 END),0) AS pending
        FROM hours h LEFT JOIN approved_hour_costs a ON a.hour_id=h.id
        WHERE h.day BETWEEN ? AND ?
    """, (start,end)).fetchone()
    expenses = c.execute("""
        SELECT COALESCE(SUM(total_cents-vat_cents),0)
        FROM expenses WHERE status IN ('approved','paid') AND day BETWEEN ? AND ?
    """, (start,end)).fetchone()[0]
    cost = round(labor['cost']) if not labor['missing'] else None
    return dict(year=year, revenue_cents=revenue,
                labor_cost_cents=cost, expense_cost_cents=expenses,
                missing_cost_hours=labor['missing'], pending_hours=labor['pending'],
                result_cents=revenue-cost-expenses if cost is not None else None)

def project_results(c, today=None):
    """Cumulative invoiced revenue and approved recorded direct costs through today."""
    today = today or date.today()
    end = today.isoformat()
    revenue = {}
    for invoice in ledger(c, today):
        if invoice['issued'] <= end:
            work = invoice['work']
            revenue[work] = revenue.get(work, 0) + invoice['net_cents']
    labor = {r['work']: r for r in c.execute("""
        SELECT h.work,
            SUM(CASE WHEN h.status='approved' THEN h.hours ELSE 0 END) AS approved_hours,
            SUM(CASE WHEN h.status='approved' THEN COALESCE(h.hours*a.rate_cents,0) ELSE 0 END) AS cost,
            SUM(CASE WHEN h.status='approved' AND (a.rate_cents IS NULL OR a.rate_cents<=0)
                THEN h.hours ELSE 0 END) AS missing,
            SUM(CASE WHEN h.status!='approved' THEN h.hours ELSE 0 END) AS pending
        FROM hours h LEFT JOIN approved_hour_costs a ON a.hour_id=h.id
        WHERE h.day<=? GROUP BY h.work
    """, (end,))}
    expenses = {r['work']: r for r in c.execute("""
        SELECT work,
            SUM(CASE WHEN status IN ('approved','paid') THEN total_cents-vat_cents ELSE 0 END) AS cost,
            SUM(CASE WHEN status IN ('draft','submitted') THEN 1 ELSE 0 END) AS pending
        FROM expenses WHERE day<=? GROUP BY work
    """, (end,))}
    rows = []
    for work in c.execute("""
        SELECT w.id,w.name,s.archived FROM works w
        LEFT JOIN record_state s ON s.module='works' AND s.record_id=w.id
        WHERE COALESCE(s.deleted,0)=0 ORDER BY w.name,w.id
    """):
        ident=work['id']
        h=labor.get(ident,dict(approved_hours=0,cost=0,missing=0,pending=0))
        e=expenses.get(ident,dict(cost=0,pending=0))
        net=revenue.get(ident,0)
        cost=None if h['missing'] else round(h['cost'])
        result=None if cost is None else net-cost-e['cost']
        rows.append(dict(work=ident,name=work['name'],archived=bool(work['archived']),
                         revenue_cents=net,approved_hours=h['approved_hours'],
                         labor_cost_cents=cost,expense_cost_cents=e['cost'],
                         pending_hours=h['pending'],missing_cost_hours=h['missing'],
                         pending_expenses=e['pending'],result_cents=result,
                         margin_percent=round(100*result/net,2) if result is not None and net>0 else None))
    return rows
