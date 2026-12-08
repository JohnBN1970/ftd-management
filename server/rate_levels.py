"""Separate rate levels; never include margin information in invoice snapshots."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

def init_rates(c):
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
 c.execute('INSERT INTO ftd_rate_levels(person,ftd_buy_cents) VALUES(?,?) ON CONFLICT(person) DO UPDATE SET ftd_buy_cents=excluded.ftd_buy_cents',(person,amount))

def director_rates(c):
 rows=c.execute("""SELECT p.id,p.name,p.inkoop,p.verkoop,r.ftd_buy_cents
 FROM people p LEFT JOIN ftd_rate_levels r ON r.person=p.id ORDER BY p.name""").fetchall()
 result=[]
 for row in rows:
  cost=cents(row['inkoop']) if row['inkoop'] is not None else None
  ftd=row['ftd_buy_cents']
  customer=cents(row['verkoop']) if row['verkoop'] is not None else None
  result.append(dict(person=row['id'],name=row['name'],
   original_cost_cents=cost,ftd_buy_cents=ftd,customer_sell_cents=customer,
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
