"""Three rate levels. Legacy people.verkoop is Opslagtarief (FTD purchase cost), never customer revenue."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

def init_sales_rates(c):
 c.execute("""CREATE TABLE IF NOT EXISTS employee_sales_rates(
  person INTEGER PRIMARY KEY REFERENCES people(id) ON DELETE CASCADE,
  rate_cents INTEGER NOT NULL CHECK(rate_cents>0),
  changed_by TEXT NOT NULL, changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
 c.execute("""CREATE TABLE IF NOT EXISTS approved_hour_sales(
  hour_id INTEGER PRIMARY KEY REFERENCES hours(id) ON DELETE CASCADE,
  rate_cents INTEGER NOT NULL CHECK(rate_cents>0),
  approved_by TEXT NOT NULL, approved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")

def init_work_sales_rates(c):
 c.execute("""CREATE TABLE IF NOT EXISTS work_sales_rates(
  work INTEGER PRIMARY KEY REFERENCES works(id) ON DELETE CASCADE,
  rate_cents INTEGER NOT NULL CHECK(rate_cents>0),
  changed_by TEXT NOT NULL, changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")

def work_sell(c,work):
 row=c.execute('SELECT rate_cents FROM work_sales_rates WHERE work=?',(work,)).fetchone()
 return row[0] if row else None

def set_work_sell(c,work,amount,actor):
 """Set a project-wide default, never rewrite frozen approval snapshots."""
 if amount is None:
  c.execute('DELETE FROM work_sales_rates WHERE work=?',(work,))
 else:
  c.execute("""INSERT INTO work_sales_rates(work,rate_cents,changed_by) VALUES(?,?,?)
   ON CONFLICT(work) DO UPDATE SET rate_cents=excluded.rate_cents,
   changed_by=excluded.changed_by,changed_at=CURRENT_TIMESTAMP""",(work,amount,actor))

def assign_work_sales(c,work,actor):
 """Explicit director action for previously approved and unpriced hours only."""
 return c.execute("""INSERT INTO approved_hour_sales(hour_id,rate_cents,approved_by)
 SELECT h.id,w.rate_cents,? FROM hours h JOIN work_sales_rates w ON w.work=h.work
 WHERE h.work=? AND h.status='approved' AND h.hours>0
 AND NOT EXISTS(SELECT 1 FROM approved_hour_sales a WHERE a.hour_id=h.id)
 AND NOT EXISTS(SELECT 1 FROM invoice_hours i WHERE i.hour_id=h.id)""",(actor,work)).rowcount

def freeze_hour_sales(c,ident,actor):
 # Project rate takes precedence; employee rate remains the legacy fallback.
 return c.execute("""INSERT INTO approved_hour_sales(hour_id,rate_cents,approved_by)
 SELECT h.id,COALESCE(w.rate_cents,r.rate_cents),? FROM hours h
 LEFT JOIN work_sales_rates w ON w.work=h.work
 LEFT JOIN employee_sales_rates r ON r.person=h.person
 WHERE h.id=? AND COALESCE(w.rate_cents,r.rate_cents) IS NOT NULL""",(actor,ident)).rowcount

def set_customer_sell(c,person,rate,actor):
 if type(person) is not int or not c.execute('SELECT 1 FROM people WHERE id=?',(person,)).fetchone():
  raise ValueError('Onbekende medewerker')
 if rate is None:
  c.execute('DELETE FROM employee_sales_rates WHERE person=?',(person,))
  return
 amount=cents(rate)
 if amount<=0: raise ValueError('Verkooptarief moet positief zijn')
 c.execute("""INSERT INTO employee_sales_rates(person,rate_cents,changed_by) VALUES(?,?,?)
 ON CONFLICT(person) DO UPDATE SET rate_cents=excluded.rate_cents,changed_by=excluded.changed_by,changed_at=CURRENT_TIMESTAMP""",(person,amount,actor))

def customer_sell(c,person):
 row=c.execute('SELECT rate_cents FROM employee_sales_rates WHERE person=?',(person,)).fetchone()
 return row[0]/100 if row else None

def assign_approved_sales(c,person,actor):
 """Explicit director action only. Never change a frozen or invoiced hour."""
 return c.execute("""INSERT INTO approved_hour_sales(hour_id,rate_cents,approved_by)
 SELECT h.id,COALESCE(w.rate_cents,r.rate_cents),? FROM hours h JOIN employee_sales_rates r ON r.person=h.person
 LEFT JOIN work_sales_rates w ON w.work=h.work
 WHERE h.person=? AND h.status='approved' AND h.hours>0
 AND NOT EXISTS(SELECT 1 FROM approved_hour_sales a WHERE a.hour_id=h.id)
 AND NOT EXISTS(SELECT 1 FROM invoice_hours i WHERE i.hour_id=h.id)""",(actor,person)).rowcount

def init_rates(c):
 init_sales_rates(c)
 init_work_sales_rates(c)
 # Keep the older, separately entered FTD purchase values for historical review.
 c.execute("""CREATE TABLE IF NOT EXISTS ftd_rate_levels(
  person INTEGER PRIMARY KEY REFERENCES people(id),
  ftd_buy_cents INTEGER NOT NULL CHECK(ftd_buy_cents>=0))""")

def cents(value):
 if isinstance(value,bool): raise ValueError('Ongeldig tarief')
 try: v=Decimal(str(value))
 except (ValueError,InvalidOperation): raise ValueError('Ongeldig tarief')
 if not v.is_finite() or v<0 or v>Decimal('100000'): raise ValueError('Ongeldig tarief')
 return int((v*100).quantize(Decimal('1'),rounding=ROUND_HALF_UP))

def set_ftd_rate(c,person,rate):
 if type(person) is not int or not c.execute('SELECT 1 FROM people WHERE id=?',(person,)).fetchone():
  raise ValueError('Onbekende medewerker')
 amount=cents(rate)
 c.execute('UPDATE people SET verkoop=? WHERE id=?',(amount/100,person))

def director_rates(c):
 rows=c.execute("""SELECT p.id,p.name,p.inkoop,p.verkoop,r.ftd_buy_cents AS legacy_ftd_buy_cents,s.rate_cents AS customer_sell_cents
 FROM people p LEFT JOIN ftd_rate_levels r ON r.person=p.id
 LEFT JOIN employee_sales_rates s ON s.person=p.id ORDER BY p.name""").fetchall()
 result=[]
 for row in rows:
  cost=cents(row['inkoop']) if row['inkoop'] is not None else None
  ftd=cents(row['verkoop']) if row['verkoop'] is not None else None
  customer=row['customer_sell_cents']
  result.append(dict(person=row['id'],name=row['name'],
   original_cost_cents=cost,ftd_buy_cents=ftd,customer_sell_cents=customer,legacy_ftd_buy_cents=row['legacy_ftd_buy_cents'],
   supplier_margin_cents=ftd-cost if ftd is not None and cost is not None else None,
   ftd_margin_cents=customer-ftd if ftd is not None and customer is not None else None,
   total_margin_cents=customer-cost if cost is not None and customer is not None else None))
 return result


def init_customer_rates(c):
 c.execute("""CREATE TABLE IF NOT EXISTS customer_hourly_rates(
 year INTEGER PRIMARY KEY CHECK(year BETWEEN 2020 AND 2100),
 rate_cents INTEGER NOT NULL CHECK(rate_cents>0),
 index_basis_points INTEGER NOT NULL DEFAULT 0,
 actor TEXT NOT NULL)""")

def customer_rates(c):
 init_customer_rates(c)
 return [dict(r) for r in c.execute('SELECT * FROM customer_hourly_rates ORDER BY year')]

def add_customer_rate(c,year,rate,index_percent,actor):
 init_customer_rates(c)
 if type(year) is not int or not 2020<=year<=2100: raise ValueError('Ongeldig jaar')
 if rate is None:
  previous=c.execute('SELECT rate_cents FROM customer_hourly_rates WHERE year=?',(year-1,)).fetchone()
  if not previous: raise ValueError('Vorig jaartarief ontbreekt')
  bp=cents(index_percent)
  if bp>10000: raise ValueError('Indexering maximaal 100 procent')
  amount=int((Decimal(previous[0])*(10000+bp)/10000).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
 else:
  amount=cents(rate)
  bp=0
 if amount<=0: raise ValueError('Tarief moet positief zijn')
 c.execute('INSERT INTO customer_hourly_rates(year,rate_cents,index_basis_points,actor) VALUES(?,?,?,?)',(year,amount,bp,actor))
 return amount
