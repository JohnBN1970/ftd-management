import os,sqlite3,secrets,hashlib,time,json
from flask import Flask,request,jsonify,abort,Response,render_template
from werkzeug.security import generate_password_hash,check_password_hash
from werkzeug.exceptions import HTTPException
import financial_rights
import record_controls as records
from security_headers import install
app=Flask(__name__)
install(app)
app.config['MAX_CONTENT_LENGTH']=2*1024*1024
DB=os.environ.get('FTD_DB','ftd.sqlite')
from companycontrol_hours_export import install_hours_export
install_hours_export(app, lambda: DB)
def db():
 c=sqlite3.connect(DB,timeout=15); c.row_factory=sqlite3.Row; c.execute('PRAGMA foreign_keys=ON'); return c
def init():
 from assignments import init_assignments
 from billing import init_billing
 from billing_contracts import init_contract_billing
 from billing_invoice_issue import init_invoice_links
 from finance import init_finance
 with db() as c:
  c.executescript("""CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY,password TEXT NOT NULL,role TEXT NOT NULL CHECK(role IN ('directie','planner','administratie','uitvoerder')),active INTEGER DEFAULT 1); CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,name TEXT REFERENCES users(name),expires INTEGER); CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY,name TEXT UNIQUE NOT NULL,inkoop REAL,verkoop REAL); CREATE TABLE IF NOT EXISTS works(id INTEGER PRIMARY KEY,name TEXT UNIQUE NOT NULL); CREATE TABLE IF NOT EXISTS hours(id INTEGER PRIMARY KEY,person INTEGER REFERENCES people(id),work INTEGER REFERENCES works(id),day TEXT NOT NULL,hours REAL CHECK(hours>=0 AND hours<=24),owner TEXT REFERENCES users(name),status TEXT DEFAULT 'open',UNIQUE(person,work,day)); CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,actor TEXT,action TEXT,stamp TEXT DEFAULT CURRENT_TIMESTAMP); CREATE TABLE IF NOT EXISTS planning(work INTEGER REFERENCES works(id),week INTEGER CHECK(week BETWEEN 1 AND 52),count REAL CHECK(count>=0),PRIMARY KEY(work,week)); CREATE TABLE IF NOT EXISTS work_access(name TEXT REFERENCES users(name),work INTEGER REFERENCES works(id),PRIMARY KEY(name,work)); CREATE TABLE IF NOT EXISTS login_attempts(name TEXT,stamp INTEGER); CREATE INDEX IF NOT EXISTS login_attempts_idx ON login_attempts(name,stamp);""")
  init_assignments(c); init_billing(c); init_contract_billing(c); init_invoice_links(c); init_finance(c)
  c.execute("CREATE TABLE IF NOT EXISTS release_acknowledgements(name TEXT NOT NULL REFERENCES users(name) ON DELETE CASCADE ON UPDATE CASCADE,version TEXT NOT NULL,acknowledged TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(name,version))")
  from rate_levels import init_rates
  init_rates(c)
  from expenses import install as install_expenses
  install_expenses(c)
  records.install(c)
  from lifecycle_archive import install as install_archive
  install_archive(c)
  from companycontrol_hour_identity import install as install_hour_identity
  install_hour_identity(c)
  from planning_year import migrate
  migrate(c)
  if 'display_name' not in {r['name'] for r in c.execute('PRAGMA table_info(users)')}:
   c.execute('ALTER TABLE users ADD COLUMN display_name TEXT')
  c.execute("UPDATE users SET display_name='Edwin' WHERE name='directie' AND (display_name IS NULL OR TRIM(display_name)='')")
  c.execute("UPDATE users SET display_name='Tomasz' WHERE name='tomasz' AND (display_name IS NULL OR TRIM(display_name)='')")
  from week_lock import init_week_locks
  init_week_locks(c)
  c.execute("""CREATE TABLE IF NOT EXISTS invoice_drafts(
   id INTEGER PRIMARY KEY, actor TEXT NOT NULL REFERENCES users(name),
   payload TEXT NOT NULL, updated TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
  install_invoice_draft_archive(c)
  from hour_invoice_drafts import install as install_hour_invoice_drafts
  install_hour_invoice_drafts(c)
  from finance import init_credits
  init_credits(c)
  c.execute("CREATE TABLE IF NOT EXISTS user_restrictions(name TEXT PRIMARY KEY REFERENCES users(name), denied TEXT NOT NULL DEFAULT '[]', person INTEGER REFERENCES people(id))")
  from employee_scope import install
  install(c)
  c.execute("CREATE TABLE IF NOT EXISTS role_screen_rights(role TEXT NOT NULL,screen TEXT NOT NULL,allowed INTEGER NOT NULL CHECK(allowed IN (0,1)),PRIMARY KEY(role,screen))")
  c.execute("CREATE TABLE IF NOT EXISTS role_function_rights(role TEXT NOT NULL,function TEXT NOT NULL,allowed INTEGER NOT NULL CHECK(allowed IN (0,1)),PRIMARY KEY(role,function))")
  c.execute("CREATE TABLE IF NOT EXISTS role_explicit_grants(role TEXT NOT NULL,function TEXT NOT NULL,PRIMARY KEY(role,function))")
  # Preserve earlier explicit denials on the split actions after upgrading.
  c.execute("""INSERT OR IGNORE INTO role_function_rights(role,function,allowed)
      SELECT role,CASE function WHEN 'works.edit' THEN 'works.add'
             WHEN 'invoices.edit' THEN 'invoices.delete' END,0
      FROM role_function_rights WHERE allowed=0 AND function IN ('works.edit','invoices.edit')""")
SCREENS=('expenses','works','people','planning','hours','invoices','ledger','dashboard','import','manage')
ROLE_SCREEN_DEFAULTS={
 'directie':set(SCREENS),
 'administratie':{'expenses','works','people','planning','hours','invoices','ledger'},
 'planner':{'works','people','planning','hours'},
 'uitvoerder':{'expenses','works','hours'}
}
SCREEN_ENDPOINTS={
 'expenses':{
  'expenses_read','expenses_save','expenses_receipt_write','expenses_ocr',
  'expenses_receipt_read','expenses_submit','expenses_review',
  'expenses_paid','expenses_totals'
 },
 'works':{'works','access_read'},
 'people':{'people'},
 'planning':{'planning','plan_write','plan_batch','assignments_read','assignments_write','assignments_batch'},
 'hours':{'hours_people','hours_read','hours_write','hours_batch','hours_roster','hours_submit','hours_release','approve','week_read'},
 'invoices':{'invoice_list','invoice_issue','manual_invoice_issue','invoice_document'},
 'ledger':{'finance_ledger','finance_payment','invoice_work_queue'},
 'dashboard':{'finance_dashboard'},
 'import':{'import_info','import_upload'},
 'manage':{'users_list','users_manage','user_rights_read','user_rights_write'}
}
FUNCTIONS={
 'expenses':{
  'view':('Declaraties bekijken',(
      'expenses_read','expenses_receipt_read','expenses_totals')),
  'edit':('Declaraties invoeren',(
      'expenses_save','expenses_receipt_write','expenses_ocr')),
  'submit':('Declaraties indienen',('expenses_submit',)),
  'approve':('Declaraties beoordelen',('expenses_review',)),
  'payment':('Declaraties betaald registreren',('expenses_paid',))
 },
 'works':{'view':('Werken bekijken',('works',)),'edit':('Werken wijzigen',('manage_work',))},
 'people':{'view':('Medewerkers bekijken',('people',)),'edit':('Medewerkers wijzigen',('manage_person',)),'rates':('Tarieven bekijken',('finance_rates',)),'rates_edit':('Tarieven wijzigen',('finance_rates_write',))},
 'planning':{'view':('Planning bekijken',('planning','assignments_read')),'edit':('Planning wijzigen',('plan_write','plan_batch','assignments_write','assignments_batch'))},
 'hours':{'view':('Uren bekijken',('hours_people','hours_read','hours_roster','week_read')),'edit':('Uren invoeren',('hours_write','hours_batch')),'submit':('Uren indienen',('hours_submit',)),'approve':('Uren goedkeuren',('approve','hours_approval_queue')),'release':('Uren vrijgeven',('hours_release',))},
 'invoices':{'view':('Facturen bekijken',('invoice_list','invoice_document')),'edit':('Facturen maken',('invoice_issue','manual_invoice_issue'))},
 'ledger':{'view':('Debiteuren bekijken',('finance_ledger',)),'payment':('Betalingen registreren',('finance_payment',))},
 'dashboard':{'view':('Dashboard bekijken',('finance_dashboard',))},
 'import':{'view':('Gegevens importeren',('import_info','import_upload'))},
 'manage':{'view':('Gebruikers beheren',('users_list','users_manage','user_rights_read','user_rights_write'))}
}
# Apply the same matrix restrictions to related API routes.
for screen,operation,extra in (
 ('invoices','view',('invoice_drafts_list','billing_contracts_read','billing_settings_read','invoice_branding','invoice_hours_preview','customers_read','invoice_work_queue','contacts_read')),
 ('invoices','edit',('invoice_drafts_save','invoice_drafts_delete','invoice_hours_drafts_sync','billing_contracts_write','billing_change_create','billing_milestone_ready','billing_milestone_reserve','billing_change_reserve','billing_invoice_issue','billing_settings_write','customers_save','customers_archive','customers_contact_save','customers_link','contacts_save','contacts_link')),
 ('hours','view',('week_lock_read','work_hours_report_pdf')),
 ('hours','approve',('week_lock_close',)),
 ('hours','release',('week_lock_release',)),
):
 label,endpoints=FUNCTIONS[screen][operation]
 FUNCTIONS[screen][operation]=(label,endpoints+extra)
for module in records.TABLES:
 for action,label in records.LABELS.items():
  FUNCTIONS[module][action]=(label,())
FUNCTIONS['invoices']['delete']=('Factuurconcept verwijderen',('invoice_drafts_delete',))
FUNCTIONS['planning']['delete']=(
 'Jaarplanning verwijderen',('delete_planning_record',))
FUNCTIONS['planning']['assignment_delete']=(
 'Inzetplanning verwijderen',('delete_assignment_record',))
FUNCTIONS['hours']['delete']=(
 'Uren verwijderen',('delete_hour_record',))
for module,screen,prefix in (
 ('planning','planning',''),
 ('assignments','planning','assignment_'),
 ('hours','hours',''),
):
 for action,label in (
  ('archive','Archiveren'),
  ('restore','Activeren'),
  ('archive_view','Archief bekijken'),
 ):
  FUNCTIONS[screen][prefix+action]=(
   module+' '+label,(module+'_lifecycle_'+action,)
  )

FUNCTIONS['invoices']['change_edit']=(
 'Meerwerkconcept wijzigen',('billing_change_edit',)
)
FUNCTIONS['invoices']['change_delete']=(
 'Meerwerkconcept verwijderen',('billing_change_delete',)
)

FUNCTIONS['invoices']['change_archive']=(
 'Meerwerk archiveren',('billing_change_archive',)
)
FUNCTIONS['invoices']['change_restore']=(
 'Meerwerk activeren',('billing_change_restore',)
)

for action,label in (
 ('edit','Contract wijzigen'),
 ('delete','Contract verwijderen'),
 ('archive','Contract archiveren'),
 ('restore','Contract activeren'),
):
 FUNCTIONS['invoices']['contract_'+action]=(
  label,('billing_contract_'+action,)
 )

FUNCTIONS['invoices']['draft_archive']=(
 'Factuurconcept archiveren',('invoice_draft_archive',)
)
FUNCTIONS['invoices']['draft_restore']=(
 'Factuurconcept activeren',('invoice_draft_restore',)
)

FUNCTION_ENDPOINTS={endpoint:(screen,operation) for screen,operations in FUNCTIONS.items() for operation,(_,endpoints) in operations.items() for endpoint in endpoints}
# Field permissions use the existing expandable role matrix.
FUNCTIONS['hours']['report']=('Urenrapport PDF maken',())
FUNCTIONS['people']['inkoop_view']=('Inkooptarief bekijken',())
FUNCTIONS['people']['verkoop_view']=('Opslagtarief bekijken',())
FUNCTIONS['people']['customer_sell_view']=('Verkooptarief bekijken',())
FIELD_DEFAULTS={'inkoop_view':{'directie'},'verkoop_view':{'directie','administratie'},'customer_sell_view':{'directie','administratie'}}
FUNCTIONS['people']['inkoop_edit']=('Inkooptarief wijzigen',())
FUNCTIONS['people']['verkoop_edit']=('Opslagtarief wijzigen',())
FUNCTIONS['people']['customer_sell_edit']=('Verkooptarief wijzigen',())
FIELD_DEFAULTS.update({'inkoop_edit':{'directie'},'verkoop_edit':{'directie'},'customer_sell_edit':{'directie'}})
for key,label in financial_rights.LABELS.items():
 FUNCTIONS['people'][key]=(label,())
 FIELD_DEFAULTS[key]={'directie','administratie'} if key in ('revenue_view','totals_view') else {'directie'}
OPERATIONAL_ARCHIVE_RIGHTS={
 (screen,prefix+action)
 for screen,prefix in (
  ('planning',''),
  ('planning','assignment_'),
  ('hours',''),
 )
 for action in ('archive','restore','archive_view')
}

DELEGABLE_FUNCTIONS={
 ('uitvoerder','hours','approve'),
 ('uitvoerder','hours','report'),
 ('uitvoerder','people','add'), ('uitvoerder','people','edit'),
 ('uitvoerder','people','inkoop_view'), ('uitvoerder','people','inkoop_edit'),
 ('uitvoerder','people','verkoop_view'), ('uitvoerder','people','verkoop_edit'),
 ('planner','planning','delete'),
 ('planner','planning','assignment_delete'),
 ('administratie','planning','delete'),
 ('administratie','planning','assignment_delete'),
 ('administratie','hours','delete'),
 ('planner','hours','delete'),
 ('uitvoerder','hours','delete'),

 ('administratie','planning','edit'),
 ('administratie','people','rates'), ('planner','people','rates'),
 ('planner','works','edit'),
 ('planner','works','add'), ('planner','people','add'), ('administratie','people','add'),
 ('administratie','people','edit'),
 ('planner','people','edit'),
 ('planner','hours','edit'),
 ('planner','hours','submit'),
}
DELEGABLE_FUNCTIONS.update(
 (role,screen,operation)
 for role in ('planner','administratie')
 for screen,operation in OPERATIONAL_ARCHIVE_RIGHTS
)

DELEGABLE_FUNCTIONS.update({
 ('administratie','invoices','change_edit'),
 ('administratie','invoices','change_delete'),
 ('administratie','invoices','change_archive'),
 ('administratie','invoices','change_restore'),
})

DELEGABLE_FUNCTIONS.update(
 ('administratie','invoices','contract_'+action)
 for action in ('edit','delete','archive','restore')
)

DELEGABLE_FUNCTIONS.update({
 ('administratie','invoices','draft_archive'),
 ('administratie','invoices','draft_restore'),
})

def function_permissions(c,role):
 result={}
 for screen,operations in FUNCTIONS.items():
  result[screen]={operation:(role in FIELD_DEFAULTS[operation] if screen=='people' and operation in FIELD_DEFAULTS else True) for operation in operations}
 for module in records.TABLES:
  for action in records.LABELS:
   result[module][action]=role=='directie' or (module=='works' and action=='add' and role=='administratie')
 for screen,prefix in (
  ('planning',''),('planning','assignment_'),('hours','')
 ):
  for action in ('archive','restore','archive_view'):
   result[screen][prefix+action]=(role=='directie')
 for operation in ('change_edit','change_delete','change_archive','change_restore'):
  result['invoices'][operation]=(role=='directie')
 for action in ('edit','delete','archive','restore'):
  result['invoices']['contract_'+action]=(role=='directie')
 for action in ('draft_archive','draft_restore'):
  result['invoices'][action]=(role=='directie')
 # Lifecycle permissions default to deny.
 for screen,operation in (
  ('planning','delete'),
  ('planning','assignment_delete'),
  ('hours','delete'),
 ):
  result[screen][operation]=(role=='directie')
 expense_defaults={
  'directie':{'view','edit','submit','approve','payment'},
  'administratie':{'view','payment'},
  'uitvoerder':{'view','edit','submit'},
  'planner':set()
 }
 for operation in result['expenses']:
  result['expenses'][operation]=operation in expense_defaults[role]
 if role!='directie':
  for row in c.execute('SELECT function,allowed FROM role_function_rights WHERE role=?',(role,)):
   screen,sep,operation=row['function'].partition('.')
   if sep and screen in result and operation in result[screen]: result[screen][operation]=bool(row['allowed'])
 for grant_role,screen,operation in DELEGABLE_FUNCTIONS:
  if role==grant_role:
   result[screen][operation]=bool(c.execute('SELECT 1 FROM role_explicit_grants WHERE role=? AND function=?',(role,screen+'.'+operation)).fetchone())
 if role!='directie':
  for screen,operation in OPERATIONAL_ARCHIVE_RIGHTS:
   if (role,screen,operation) not in DELEGABLE_FUNCTIONS:
    result[screen][operation]=False
 return result
@app.get('/roles/functions')
def role_functions_read():
 auth('directie')
 with db() as c:
  return jsonify({'labels':{screen:{op:label for op,(label,_) in operations.items()} for screen,operations in FUNCTIONS.items()},'rights':{role:function_permissions(c,role) for role in ROLE_SCREEN_DEFAULTS}})
@app.post('/roles/functions')
def role_functions_write():
 u=auth('directie');d=payload();role=d.get('role');screen=d.get('screen');operation=d.get('function');allowed=d.get('allowed')
 if role not in ('administratie','planner','uitvoerder') or screen not in FUNCTIONS or operation not in FUNCTIONS[screen] or type(allowed) is not bool: abort(400)
 if allowed and (screen,operation) in OPERATIONAL_ARCHIVE_RIGHTS:
  if (role,screen,operation) not in DELEGABLE_FUNCTIONS: abort(403)


 # Matrix configuration is editable; existing endpoint role guards remain authoritative.
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  if allowed and not screen_permissions(c,role)[screen]: abort(409)
  c.execute('INSERT INTO role_function_rights(role,function,allowed) VALUES(?,?,?) ON CONFLICT(role,function) DO UPDATE SET allowed=excluded.allowed',(role,screen+'.'+operation,int(allowed)))
  if (role,screen,operation) in DELEGABLE_FUNCTIONS:
   if allowed: c.execute('INSERT OR IGNORE INTO role_explicit_grants VALUES(?,?)',(role,screen+'.'+operation))
   else: c.execute('DELETE FROM role_explicit_grants WHERE role=? AND function=?',(role,screen+'.'+operation))
  c.execute('DELETE FROM sessions WHERE name IN (SELECT name FROM users WHERE role=?)',(role,))
  c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],f'role function {role}/{screen}.{operation}={int(allowed)}'))
 return jsonify(ok=True)
def screen_permissions(c,role):
 result={k:k in ROLE_SCREEN_DEFAULTS[role] for k in SCREENS}
 if role!='directie':
  for row in c.execute('SELECT screen,allowed FROM role_screen_rights WHERE role=?',(role,)):
   if row['screen'] in result: result[row['screen']]=bool(row['allowed'])
 return result
@app.get('/roles/screens')
def role_screens_read():
 auth('directie')
 with db() as c: return jsonify({role:screen_permissions(c,role) for role in ROLE_SCREEN_DEFAULTS})
@app.post('/roles/screens')
def role_screens_write():
 u=auth('directie');d=payload(); role=d.get('role');screen=d.get('screen');allowed=d.get('allowed')
 if role not in ('administratie','planner','uitvoerder') or screen not in SCREENS or type(allowed) is not bool: abort(400)
 # A matrix may only narrow the existing role boundary, not expand server authority.
 # Matrix configuration is editable; existing endpoint role guards remain authoritative.
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  c.execute('INSERT INTO role_screen_rights(role,screen,allowed) VALUES(?,?,?) ON CONFLICT(role,screen) DO UPDATE SET allowed=excluded.allowed',(role,screen,int(allowed)))
  c.execute('DELETE FROM sessions WHERE name IN (SELECT name FROM users WHERE role=?)',(role,))
  c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],f'role screen {role}/{screen}={int(allowed)}'))
 return jsonify(ok=True)
def tokenhash():
 return hashlib.sha256(request.headers.get('Authorization','').removeprefix('Bearer ').encode()).hexdigest()
def auth(*roles):
 with db() as c: u=c.execute('SELECT u.name,u.role FROM sessions s JOIN users u ON u.name=s.name WHERE s.token=? AND s.expires>? AND u.active=1',(tokenhash(),time.time())).fetchone()
 if not u: abort(401)
 rule=FUNCTION_ENDPOINTS.get(request.endpoint)
 if request.endpoint in ('manage_work','manage_person') and request.method=='POST' and payload().get('id') is None:
  rule=(rule[0],'add')
 if request.endpoint=='week_lock_close' and u['role']=='uitvoerder': abort(403)
 if roles and u['role'] not in roles:
  if not rule or (u['role'],*rule) not in DELEGABLE_FUNCTIONS: abort(403)
 if u['role']!='directie':
  with db() as c:
   permitted=screen_permissions(c,u['role'])
  if any(request.endpoint in endpoints and not permitted[screen] for screen,endpoints in SCREEN_ENDPOINTS.items()): abort(403)
  if request.endpoint in financial_rights.DOCUMENT_ROUTES:
   with db() as c: fields=function_permissions(c,u['role'])['people']
   if not all(fields[key] for key in ('revenue_view','totals_view','verkoop_view','customer_sell_view')): abort(403)
  function_rule=rule
  if function_rule:
   screen,operation=function_rule
   with db() as c: enabled=function_permissions(c,u['role'])[screen][operation]
   if not permitted[screen] or not enabled: abort(403)
 if u['role']!='directie':
  with db() as c: restriction=c.execute('SELECT denied FROM user_restrictions WHERE name=?',(u['name'],)).fetchone()
  if restriction:
   blocked=set(json.loads(restriction['denied']))
   aliases={'hours_approval_queue':{'approve','hours_read'},'approve':{'hours_read'},'work_hours_report_pdf':{'hours_read'},'manage_person':{'people'},'contacts_save':{'customers_contact_save'},'contacts_link':{'customers_contact_save'},
            'customers_contact_save':{'contacts_save','contacts_link'}}
   if blocked.intersection({request.endpoint}|aliases.get(request.endpoint,set())): abort(403)
 return u
def payload():
 d=request.get_json()
 if not isinstance(d,dict): abort(400)
 return d
@app.get('/')
def index(): return render_template('index.html')
@app.get('/health')
def health(): return 'FTD-ready'
# Update the stable release identifier and user-facing notes with each release.
RELEASE_VERSION = '2026-12-30-searchable-hours'
def release_notes(role):
 changes=['Uren en declaraties blijven na indiening zichtbaar in het eigen overzicht.',
          'Deze melding verschijnt bij een nieuwe release totdat je deze bevestigt.']
 changes.insert(0,'Zoek op project of medewerker in de keuzelijsten van Uren en de PDF-urenrapportage.')
 if role=='uitvoerder':
  changes.insert(0,'Eén urenwerkblad: wissel tussen per project en per medewerker. Medewerkersbeheer staat apart; de gekozen week blijft behouden.')
 if role in ('directie','uitvoerder'):
  changes.insert(0,'Met expliciete bevoegdheid kan de uitvoerder medewerkers toevoegen, inkoop- en opslagtarieven beheren en eigen urenrapporten downloaden.')
 if role=='directie':
  changes.insert(0,'Werken en het financiële dashboard tonen het projectresultaat en de marge op basis van gefactureerde omzet, goedgekeurde uren en declaraties.')
  changes.insert(1,'Projectprijs en projectuurtarief zijn rechtstreeks bij Werken in te stellen.')
 elif role=='administratie':
  changes.insert(0,'Projectprijs is rechtstreeks bij Werken beschikbaar als je daarvoor bevoegd bent.')
 return dict(version=RELEASE_VERSION,title='Wat is er nieuw in FTD?',changes=changes)

@app.post('/release/acknowledge')
def release_acknowledge():
 u=auth()
 if payload().get('version')!=RELEASE_VERSION: abort(409)
 with db() as c:
  c.execute('INSERT OR IGNORE INTO release_acknowledgements(name,version) VALUES(?,?)',(u['name'],RELEASE_VERSION))
 return jsonify(ok=True)

@app.post('/login')
def login():
 d=payload(); name=d.get('name'); pw=d.get('password')
 if not isinstance(name,str) or len(name)>128 or not isinstance(pw,str) or len(pw)>1024: abort(400)
 with db() as c:
  c.execute('BEGIN IMMEDIATE'); now=int(time.time())
  c.execute('DELETE FROM login_attempts WHERE stamp<?',(now-900,))
  if c.execute('SELECT count(*) FROM login_attempts WHERE name=?',(name.lower(),)).fetchone()[0]>=5: abort(429)
  c.execute('INSERT INTO login_attempts VALUES(?,?)',(name.lower(),now))
 with db() as c:
  u=c.execute('SELECT * FROM users WHERE name=? AND active=1',(name,)).fetchone()
  if not u or not check_password_hash(u['password'],pw): abort(401)
  c.execute('DELETE FROM login_attempts WHERE name=?',(name.lower(),))
  t=secrets.token_urlsafe(32); c.execute('INSERT INTO sessions VALUES(?,?,?)',(hashlib.sha256(t.encode()).hexdigest(),name,now+3600))
  restriction=c.execute('SELECT denied FROM user_restrictions WHERE name=?',(name,)).fetchone()
  screens=screen_permissions(c,u['role'])
  rights=function_permissions(c,u['role'])
  for module,name in records.TABLES.items():
   restricted=restriction and u['role']!='directie' and 'manage_'+name in json.loads(restriction['denied'])
   if u['role']=='uitvoerder':
    if module=='people':
     for action in ('archive','activate','delete','history','customer_sell_view','customer_sell_edit'):
      rights[module][action]=False
     if not screens['people'] or not rights[module]['view'] or restricted:
      for action in ('add','edit'): rights[module][action]=False
    else:
     for action in ('edit',*records.LABELS): rights[module][action]=False
   elif restricted:
    for action in ('edit',*records.LABELS): rights[module][action]=False
  if restriction and u['role']!='directie' and 'manage_person' in json.loads(restriction['denied']): rights['people']['edit']=False
  release=None if c.execute('SELECT 1 FROM release_acknowledgements WHERE name=? AND version=?',(u['name'],RELEASE_VERSION)).fetchone() else release_notes(u['role'])
 return jsonify(release=release,functions=rights,token=t,role=u['role'],screens=screens,display_name=(u['display_name'] if 'display_name' in u.keys() else None) or u['name'],account_name=u['name'],denied=json.loads(restriction['denied']) if restriction and u['role']!='directie' else [])
@app.post('/logout')
def logout():
 auth()
 with db() as c: c.execute('DELETE FROM sessions WHERE token=?',(tokenhash(),))
 return jsonify(ok=True)
def list_records(c,u,module,columns):
 status=request.args.get('status','active')
 if status not in ('active','archived','all'): abort(400)
 where=['s.deleted=0']; args=[module]
 if status!='all':
  where.append('s.archived=?'); args.append(int(status=='archived'))
 if u['role']=='uitvoerder':
  if module=='works':
   where.append('r.id IN (SELECT work FROM work_access WHERE name=?)')
  else:
   where.append(employee_filter('r.id'))
   args.append(u['name'])
  args.append(u['name'])
 fields=','.join('r.'+key for key in columns)
 if 'status' in request.args: fields+=',s.archived,s.generation'
 query=f'SELECT {fields} FROM {module} r JOIN record_state s ON s.module=? AND s.record_id=r.id WHERE '
 return jsonify([dict(row) for row in c.execute(query+' AND '.join(where)+' ORDER BY r.name',args)])

@app.route('/records/<module>/<int:ident>/<action>',methods=['GET','POST'])
def record_action(module,ident,action):
 u=auth()
 if module not in records.TABLES or action not in ('archive','activate','history','delete'): abort(404)
 if (action=='history')!=(request.method=='GET'): abort(405)
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  rights=function_permissions(c,u['role'])[module]
  restrictions=c.execute('SELECT denied FROM user_restrictions WHERE name=?',(u['name'],)).fetchone()
  denied=json.loads(restrictions[0]) if restrictions and u['role']!='directie' else []
  if (not screen_permissions(c,u['role'])[module] or not rights['view'] or not rights[action]
      or u['role']=='uitvoerder' or module in denied or 'manage_'+records.TABLES[module] in denied): abort(403)
  current=records.state(c,module,ident)
  if current is None: abort(404)
  if action=='history':
   return jsonify([dict(r) for r in c.execute('SELECT actor,action,stamp FROM record_events WHERE generation=? ORDER BY id DESC',(current['generation'],))])
  status=records.lifecycle(c,module,ident,action,u['name'],payload().get('generation'))
  if status!=200: abort(status)
 return jsonify(ok=True)

@app.get('/people')
def people():
 u=auth()
 with db() as c:
  rights=function_permissions(c,u['role'])['people']
  cols=['id','name']+[k for k in ('inkoop','verkoop') if rights[k+'_view']]
  response=list_records(c,u,'people',cols)
  if u['role']=='uitvoerder' or not rights['customer_sell_view']: return response
  from rate_levels import customer_sell
  rows=response.get_json()
  for row in rows: row['customer_sell']=customer_sell(c,row['id'])
  return jsonify(rows)
@app.get('/finance/customer-rates')
def customer_rates_read():
 auth('directie')
 from rate_levels import customer_rates
 with db() as c: return jsonify(customer_rates(c))

@app.post('/finance/customer-rates')
def customer_rates_write():
 u=auth('directie'); d=payload()
 from rate_levels import add_customer_rate
 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   amount=add_customer_rate(c,d.get('year'),d.get('rate'),d.get('index_percent'),u['name'])
   c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],'customer rate year '+str(d.get('year'))))
 except (ValueError,TypeError,sqlite3.IntegrityError): abort(409)
 return jsonify(rate_cents=amount)

@app.get('/finance/rates')
def finance_rates():
 u=auth('directie')
 from rate_levels import director_rates
 with db() as c: return jsonify(financial_rights.safe_rates(director_rates(c),function_permissions(c,u['role'])['people']))

@app.post('/finance/rates')
def finance_rates_write():
 u=auth('directie'); d=payload()
 from rate_levels import set_ftd_rate
 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   old=c.execute('SELECT verkoop FROM people WHERE id=?',(d.get('person'),)).fetchone()
   state=records.state(c,'people',d.get('person'))
   if old is None or state is None or state['archived']: abort(409)
   if 'expected' in d and d['expected']!=old['verkoop']: abort(409)
   set_ftd_rate(c,d.get('person'),d.get('ftd_buy'))
   c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],json.dumps({'action':'Opslagtarief medewerker gewijzigd','person':d.get('person'),'before':old['verkoop'],'after':float(d['ftd_buy'])})))
 except (ValueError,TypeError): abort(400)
 return jsonify(ok=True)

@app.get('/works')
def works():
 u=auth()
 with db() as c:
  response=list_records(c,u,'works',['id','name'])
  if 'status' not in request.args or u['role']=='uitvoerder': return response
  from billing import contract_mode
  rows=response.get_json()
  for row in rows:
   row['billing_mode']=contract_mode(c,row['id'])
  return jsonify(rows)
@app.get('/works/sales-rates')
def work_sales_rates_read():
 auth('directie')
 with db() as c:
  return jsonify([dict(r) for r in c.execute("""SELECT w.id AS work,w.name,s.generation,
   r.rate_cents, (SELECT COUNT(*) FROM hours h WHERE h.work=w.id AND h.status='approved'
   AND h.hours>0 AND NOT EXISTS(SELECT 1 FROM approved_hour_sales a WHERE a.hour_id=h.id)
   AND NOT EXISTS(SELECT 1 FROM invoice_hours i WHERE i.hour_id=h.id)) AS unpriced_count
   FROM works w JOIN record_state s ON s.module='works' AND s.record_id=w.id
   LEFT JOIN work_sales_rates r ON r.work=w.id
   WHERE s.deleted=0 AND s.archived=0 ORDER BY w.name""")])

@app.post('/works/sales-rates')
def work_sales_rates_write():
 u=auth('directie'); d=payload()
 from rate_levels import work_sell,set_work_sell,assign_work_sales
 work,amount,expected=d.get('work'),d.get('rate_cents'),d.get('expected_rate_cents')
 apply_existing=d.get('assign_existing_sales',False)
 if (type(work) is not int or type(d.get('generation')) is not int
     or 'rate_cents' not in d or 'expected_rate_cents' not in d
     or (amount is not None and (type(amount) is not int or not 1<=amount<=10000000))
     or (expected is not None and type(expected) is not int)
     or type(apply_existing) is not bool or (apply_existing and amount is None)): abort(400)
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  state=records.state(c,'works',work)
  if not state or state['archived'] or state['generation']!=d['generation']: abort(409)
  before=work_sell(c,work)
  if before!=expected: abort(409)
  set_work_sell(c,work,amount,u['name'])
  assigned=assign_work_sales(c,work,u['name']) if apply_existing else 0
  c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],json.dumps(
   dict(action='verkooptarief werk gewijzigd',work=work,before=before,after=amount,assigned=assigned))))
  records.event(c,state['generation'],u['name'],'verkooptarief gewijzigd')
  if apply_existing:
   from hour_invoice_drafts import sync_all
   sync_all(c,u['name'],only_work=work)
 return jsonify(ok=True,assigned_sales=assigned)

@app.post('/planning/records/delete')
def delete_planning_record():
 u=auth('directie')
 d=payload()
 from planning_year import valid_week
 work,week,expected=d.get('work'),d.get('week'),d.get('expected')
 year=d.get('year',2027)
 if type(work) is not int or not valid_week(year,week): abort(400)
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  old=c.execute('SELECT count FROM planning WHERE work=? AND year=? AND week=?',(work,year,week)).fetchone()
  if not old: abort(404)
  if old['count']!=expected: abort(409)
  if c.execute("SELECT 1 FROM week_locks WHERE year=? AND week=? AND status='closed'",(year,week)).fetchone(): abort(409)
  c.execute('DELETE FROM planning WHERE work=? AND year=? AND week=?',(work,year,week))
  c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',
   (u['name'],f'planning verwijderd {work}/{year}/{week}: {expected}'))
 return jsonify(ok=True)

@app.post('/assignments/records/delete')
def delete_assignment_record():
 from week_lock import assert_open
 from datetime import date
 u=auth('directie')
 d=payload()
 person,work,day,expected=d.get('person'),d.get('work'),d.get('day'),d.get('expected')
 if type(person) is not int or type(work) is not int or type(expected) is not int: abort(400)
 try:
  if not 2020<=date.fromisoformat(day).isocalendar().year<=2100: abort(400)
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   assert_open(c,day)
   old=c.execute('SELECT revision,planned FROM assignments WHERE person=? AND work=? AND day=?',(person,work,day)).fetchone()
   if not old: abort(404)
   if old['revision']!=expected: abort(409)
   if c.execute('SELECT 1 FROM hours WHERE person=? AND work=? AND day=?',(person,work,day)).fetchone(): abort(409)
   c.execute('DELETE FROM assignments WHERE person=? AND work=? AND day=?',(person,work,day))
   c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',
    (u['name'],f'inzet verwijderd {person}/{work}/{day}: {old["planned"]}'))
 except (ValueError,TypeError): abort(400)
 except RuntimeError: abort(409)
 return jsonify(ok=True)

def require_editable_hour(c, row):
 from week_lock import is_closed
 if is_closed(c,row['day']) or c.execute(
  'SELECT 1 FROM invoice_hours WHERE hour_id=?',(row['id'],)
 ).fetchone(): abort(409)

@app.post('/hours/records/row/delete',defaults={'ident':None})
@app.post('/hours/records/<int:ident>/delete')
def delete_hour_record(ident):
 from datetime import date
 u=auth('directie')
 d=payload()
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  if ident is None:
   if u['role']!='directie': abort(403)
   try:
    start=date.fromisocalendar(d['year'],d['week'],1)
    end=date.fromisocalendar(d['year'],d['week'],7)
   except (TypeError,KeyError,ValueError): abort(400)
   rows=c.execute('SELECT * FROM hours WHERE person=? AND work=? AND day BETWEEN ? AND ? ORDER BY day',
    (d.get('person'),d.get('work'),str(start),str(end))).fetchall()
   if not rows or d.get('expected')!=[[r['id'],r['day'],r['hours'],r['owner']] for r in rows]: abort(409)
  else:
   old=c.execute('SELECT * FROM hours WHERE id=?',(ident,)).fetchone()
   if not old: abort(404)
   rows=[old]
   if old['hours']!=d.get('expected'): abort(409)
   if 'day' in d and any(d.get(k)!=old[k] for k in ('day','person','work','owner')): abort(409)
  for old in rows:
   require_editable_hour(c,old)
   if old['status'] not in ('open','submitted','approved'): abort(409)
   if u['role']!='directie' and (old['status']!='open' or old['owner']!=u['name']): abort(409)
   if ident is not None and 'status' in d and d['status']!=old['status']: abort(409)
   if u['role']=='uitvoerder':
    from access import allowed
    if not employee_permits(c,u['name'],old['person']) or not allowed(c,u['name'],old['work'],old['person']): abort(403)
   if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='approved_hour_costs'").fetchone():
    c.execute('DELETE FROM approved_hour_costs WHERE hour_id=?',(old['id'],))
   c.execute('DELETE FROM hours WHERE id=?',(old['id'],))
   from hour_invoice_drafts import sync_all
   sync_all(c,u['name'],old['work'])
   c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',
    (u['name'],f"uren verwijderd {old['id']}: {old['person']}/{old['work']}/{old['day']}: {old['hours']} uur ({old['owner']}, {old['status']})"))
 return jsonify(ok=True)

@app.post('/hours/records/<int:ident>/correct')
def correct_hour_record(ident):
 import math
 u=auth('directie')
 d=payload()
 value,reason=d.get('hours'),d.get('reason') or ''
 if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=24: abort(400)
 if not isinstance(reason,str): abort(400)
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  old=c.execute('SELECT * FROM hours WHERE id=?',(ident,)).fetchone()
  if not old: abort(404)
  require_editable_hour(c,old)
  if old['status'] not in ('open','submitted','approved') or any(d.get(k)!=old[k] for k in ('person','work','day','owner','status')) or old['hours']!=d.get('expected'): abort(409)
  total=c.execute('SELECT COALESCE(SUM(hours),0) FROM hours WHERE person=? AND day=? AND id<>?',
   (old['person'],old['day'],ident)).fetchone()[0]
  if total+value>24: abort(400)
  c.execute("UPDATE hours SET hours=?,status='submitted' WHERE id=?",(value,ident))
  if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='approved_hour_costs'").fetchone():
   c.execute('DELETE FROM approved_hour_costs WHERE hour_id=?',(ident,))
  c.execute('DELETE FROM approved_hour_sales WHERE hour_id=?',(ident,))
  from hour_invoice_drafts import sync_hour
  sync_hour(c,ident,u['name'])
  c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],
   f"uren gecorrigeerd {ident}: {old['person']}/{old['work']}/{old['day']} ({old['owner']}): {old['hours']} ({old['status']}) → {value} (submitted). {reason.strip()}"))
 return jsonify(ok=True)

@app.get('/hours/records/history')
def hour_record_history():
 auth('directie')
 with db() as c:
  return jsonify([dict(r) for r in c.execute("SELECT actor,stamp,action FROM audit WHERE action LIKE 'uren verwijderd %' OR action LIKE 'uren gecorrigeerd %' ORDER BY id DESC")])

def operational_lifecycle(module,action):
 import lifecycle_archive as archive
 u=auth('directie')
 try:
  with db() as c:
   if action=='archive_view':
    return jsonify(archive.read(
     c,module,request.args.get('status','archived')
    ))
   d=payload()
   c.execute('BEGIN IMMEDIATE')
   if action=='archive':
    ident=archive.archive_record(
     c,module,d['key'],d['expected'],u['name']
    )
    if module=='hours':
     from hour_invoice_drafts import sync_all
     sync_all(c,u['name'])
    return jsonify(ok=True,id=ident)
   if type(d['id']) is not int: abort(400)
   archive.restore_record(c,module,d['id'],u['name'])
   if module=='hours':
    from hour_invoice_drafts import sync_all
    sync_all(c,u['name'])
   return jsonify(ok=True)
 except LookupError: abort(404)
 except (ValueError,TypeError,KeyError): abort(400)
 except (RuntimeError,sqlite3.IntegrityError): abort(409)

for lifecycle_module in ('planning','assignments','hours'):
 for lifecycle_action in ('archive','restore','archive_view'):
  app.add_url_rule(
   '/'+lifecycle_module+'/records/'+lifecycle_action,
   endpoint=lifecycle_module+'_lifecycle_'+lifecycle_action,
   view_func=lambda m=lifecycle_module,a=lifecycle_action:
    operational_lifecycle(m,a),
   methods=['GET' if lifecycle_action=='archive_view' else 'POST']
  )

@app.get('/planning')
def planning():
 auth('directie','planner','administratie')
 year=request.args.get('year')
 if year is None:
  year=2027
 else:
  try: year=int(year)
  except ValueError: abort(400)
 if not 2020<=year<=2100: abort(400)
 with db() as c:
  return jsonify([dict(r) for r in c.execute(
   'SELECT * FROM planning WHERE year=?',(year,)
  )])
def mutate(fn,roles,batch=False,limit=5000):
 u=auth(*roles); rows=request.get_json() if batch else [payload()]
 if not isinstance(rows,list) or len(rows)>limit: abort(400)
 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   for d in rows:
    if not isinstance(d,dict): abort(400)
    for module,key in records.TABLES.items():
     if key in d:
      state=records.state(c,module,d[key])
      if state and state['archived']: abort(409)
    fn(c,d,u)
 except (ValueError,KeyError,TypeError,sqlite3.IntegrityError): abort(400)
 except RuntimeError: abort(409)
 return jsonify(ok=True,count=len(rows))
def plan(c,d,u):
 from mutations import change_plan
 change_plan(c,d['work'],d['week'],d['count'],d['expected'],u['name'],d.get('year',2027))
@app.post('/planning')
def plan_write(): return mutate(plan,('directie','planner'))
@app.post('/planning/batch')
def plan_batch(): return mutate(plan,('directie','planner'),True,10000)
from employee_scope import permits as employee_permits
def employee_filter(column):
 return "(EXISTS(SELECT 1 FROM employee_scope WHERE name=? AND mode='all') OR "+column+" IN (SELECT m.person FROM employee_scope_members m JOIN employee_scope s ON s.name=m.name WHERE m.name=? AND s.mode='selected'))"
def hour(c,d,u):
 from access import allowed
 from hours_chain import record
 if u['role']=='uitvoerder' and not employee_permits(c,u['name'],d['person']): abort(403)
 if u['role']=='uitvoerder' and not allowed(c,u['name'],d['work']): abort(403)
 record(c,d['person'],d['work'],d['day'],d['hours'],u['name'],d.get('expected'))
@app.post('/hours')
def hours_write(): return mutate(hour,('directie','administratie','uitvoerder'))
@app.post('/hours/batch')
def hours_batch(): return mutate(hour,('directie','administratie','uitvoerder'),True)
@app.get('/hours')
def hours_read():
 u=auth(); q='SELECT hours.*,EXISTS(SELECT 1 FROM invoice_hours WHERE hour_id=hours.id) AS invoiced FROM hours'; args=()
 if u['role']=='uitvoerder': q+=' WHERE owner=? AND work IN (SELECT work FROM work_access WHERE name=?)'; args=(u['name'],u['name'])
 with db() as c:
  if u['role']=='uitvoerder': q+=' AND '+employee_filter('person'); args+=(u['name'],u['name'])
  return jsonify([dict(r) for r in c.execute(q,args)])
@app.get('/week/<int:week>')
def week_read(week):
 auth('directie','administratie','planner')
 from hours_chain import week_rows
 from planning_year import valid_week
 try: year=int(request.args.get('year',2027))
 except (ValueError,TypeError): abort(400)
 if not valid_week(year,week): abort(400)
 with db() as c: return jsonify(week_rows(c,week,year=year))
@app.post('/hours/submit')
def hours_submit():
 u=auth('directie','administratie','uitvoerder')
 d=payload()
 day=d.get('day'); week=d.get('week')
 if (day is None)==(week is None): abort(400)
 from datetime import date
 try:
  if day is not None:
   date.fromisoformat(day)
   if not 2020<=date.fromisoformat(day).isocalendar().year<=2100: abort(400)
   start=end=day
  else:
   from planning_year import valid_week
   year=d.get('year',2027)
   if not valid_week(year,week): abort(400)
   start=date.fromisocalendar(year,week,1).isoformat()
   end=date.fromisocalendar(year,week,7).isoformat()
 except ValueError: abort(400)
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  from week_lock import assert_open
  assert_open(c,start)
  if u['role']=='uitvoerder':
   query="SELECT id FROM hours WHERE owner=? AND work IN (SELECT work FROM work_access WHERE name=?) AND day BETWEEN ? AND ? AND status='open' AND "+employee_filter('person')
   ids=[r[0] for r in c.execute(query,(u['name'],u['name'],start,end,u['name'],u['name']))]
  else:
   owner=d.get('owner',u['name'])
   if owner!=u['name'] and u['role']!='directie': abort(403)
   ids=[r[0] for r in c.execute("SELECT id FROM hours WHERE owner=? AND day BETWEEN ? AND ? AND status='open'",(owner,start,end))]
  if not ids: abort(409)
  c.executemany("UPDATE hours SET status='submitted' WHERE id=? AND status='open'",[(i,) for i in ids])
  c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],f"hours submitted {start}..{end}: {len(ids)}"))
 return jsonify(ok=True,count=len(ids))

@app.post('/hours/<int:id>/release')
def hours_release(id):
 u=auth('directie')
 d=payload()
 reason=d.get('reason')
 if not isinstance(reason,str) or not reason.strip(): abort(400)
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  row=c.execute('SELECT day,status FROM hours WHERE id=?',(id,)).fetchone()
  if not row or row['status'] not in ('submitted','approved'): abort(409)
  from week_lock import assert_open
  assert_open(c,row['day'])
  if c.execute('SELECT 1 FROM invoice_hours WHERE hour_id=?',(id,)).fetchone(): abort(409)
  c.execute("UPDATE hours SET status='open' WHERE id=?",(id,))
  c.execute('CREATE TABLE IF NOT EXISTS approved_hour_costs(hour_id INTEGER PRIMARY KEY REFERENCES hours(id) ON DELETE CASCADE, rate_cents INTEGER NOT NULL, approved_by TEXT NOT NULL, approved_at TEXT DEFAULT CURRENT_TIMESTAMP)')
  c.execute('DELETE FROM approved_hour_costs WHERE hour_id=?',(id,))
  c.execute('DELETE FROM approved_hour_sales WHERE hour_id=?',(id,))
  from hour_invoice_drafts import sync_hour
  sync_hour(c,id,u['name'])
  c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],f"hours released {id}: {reason.strip()}"))
 return jsonify(ok=True)

@app.get('/hours/approval-queue')
def hours_approval_queue():
 u=auth('uitvoerder')
 if u['role']!='uitvoerder': abort(403)
 with db() as c:
  if not screen_permissions(c,u['role'])['hours']: abort(403)
  if not function_permissions(c,u['role'])['hours']['view']: abort(403)
  if not function_permissions(c,u['role'])['hours']['approve']: abort(403)
  rows=c.execute(
   "SELECT hours.id,hours.day,hours.hours,hours.owner,"
   "people.name AS employee,works.name AS project "
   "FROM hours JOIN people ON people.id=hours.person "
   "JOIN works ON works.id=hours.work "
   "WHERE hours.status='submitted' AND hours.owner<>? "
   "AND hours.work IN (SELECT work FROM work_access WHERE name=?) "
   "AND "+employee_filter('person')+
   " ORDER BY hours.day,hours.id",
   (u['name'],u['name'],u['name'],u['name']))
  return jsonify([dict(r) for r in rows])

@app.post('/approve/<int:id>')
def approve(id):
 u=auth('directie','administratie')
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  if u['role']=='uitvoerder':
   if not c.execute('SELECT 1 FROM sessions s JOIN users u ON u.name=s.name WHERE s.token=? AND s.name=? AND s.expires>? AND u.active=1 AND u.role=?',(tokenhash(),u['name'],time.time(),u['role'])).fetchone(): abort(401)
   restricted=c.execute('SELECT denied FROM user_restrictions WHERE name=?',(u['name'],)).fetchone()
   if restricted and set(json.loads(restricted[0])).intersection({'approve','hours_read'}): abort(403)
   if not all(function_permissions(c,u['role'])['hours'][key] for key in ('view','approve')): abort(403)
   if not screen_permissions(c,u['role'])['hours']: abort(403)
   permitted=c.execute(
    'SELECT id FROM hours WHERE id=? AND work IN (SELECT work FROM work_access WHERE name=?) AND '+employee_filter('person'),
    (id,u['name'],u['name'],u['name'])).fetchone()
   if not permitted: abort(403)
  # A released week from an older version may have left pricing snapshots behind.
  # Only an unbilled submitted hour can be approved again.
  r=c.execute("UPDATE hours SET status='approved' WHERE id=? AND status='submitted' AND owner<>? AND NOT EXISTS(SELECT 1 FROM invoice_hours i WHERE i.hour_id=hours.id)",(id,u['name']))
  if r.rowcount!=1: abort(409)
  c.execute('CREATE TABLE IF NOT EXISTS approved_hour_costs(hour_id INTEGER PRIMARY KEY REFERENCES hours(id) ON DELETE CASCADE, rate_cents INTEGER NOT NULL, approved_by TEXT NOT NULL, approved_at TEXT DEFAULT CURRENT_TIMESTAMP)')
  c.execute('DELETE FROM approved_hour_costs WHERE hour_id=?',(id,))
  c.execute("INSERT OR REPLACE INTO approved_hour_costs(hour_id,rate_cents,approved_by) SELECT h.id,CAST(ROUND(p.verkoop*100) AS INTEGER),? FROM hours h JOIN people p ON p.id=h.person WHERE h.id=? AND p.verkoop IS NOT NULL AND p.verkoop>0",(u['name'],id))
  c.execute('DELETE FROM approved_hour_sales WHERE hour_id=?',(id,))
  from rate_levels import freeze_hour_sales
  freeze_hour_sales(c,id,u['name'])
  from hour_invoice_drafts import sync_hour
  sync_hour(c,id,u['name'])
  c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],f'approved {id}'))
 return jsonify(ok=True)
@app.post('/week-locks/permissions')
def week_lock_permission_write():
  u=auth('directie')
  d=payload()
  if not isinstance(d.get('name'),str) or type(d.get('can_release')) is not bool: abort(400)
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   if not c.execute('SELECT 1 FROM users WHERE name=?',(d['name'],)).fetchone(): abort(404)
   c.execute('INSERT INTO week_lock_permissions(name,can_release) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET can_release=excluded.can_release',(d['name'],int(d['can_release'])))
   c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],f"week release permission {d['name']}={d['can_release']}"))
  return jsonify(ok=True)

@app.get('/week-locks/<int:year>/<int:week>')
def week_lock_read(year,week):
  u=auth('directie','administratie','planner','uitvoerder')
  from planning_year import valid_week
  if not valid_week(year,week): abort(400)
  from week_lock import can_release
  with db() as c:
   r=c.execute('SELECT * FROM week_locks WHERE year=? AND week=?',(year,week)).fetchone()
   return jsonify(status=r['status'] if r else 'open',can_release=u['role']!='uitvoerder' and can_release(c,u['name']),checked_by=r['checked_by'] if r and u['role']!='uitvoerder' else None)

@app.post('/week-locks/<int:year>/<int:week>/close')
def week_lock_close(year,week):
  u=auth('directie','administratie')
  from week_lock import close_week
  try:
   with db() as c: close_week(c,year,week,u['name'])
  except ValueError: abort(400)
  except RuntimeError: abort(409)
  return jsonify(ok=True)

@app.post('/week-locks/<int:year>/<int:week>/release')
def week_lock_release(year,week):
  u=auth('directie')
  from week_lock import release_week
  try:
   with db() as c:
    c.execute('BEGIN IMMEDIATE')
    from datetime import date
    from hour_invoice_drafts import sync_period
    start=date.fromisocalendar(year,week,1).isoformat(); end=date.fromisocalendar(year,week,7).isoformat()
    affected=[tuple(r) for r in c.execute("SELECT id,work FROM hours WHERE status='approved' AND day BETWEEN ? AND ?",(start,end))]
    release_week(c,year,week,u['name'],payload().get('reason'))
    c.executemany('DELETE FROM approved_hour_sales WHERE hour_id=?',[(ident,) for ident,_ in affected])
    c.execute('CREATE TABLE IF NOT EXISTS approved_hour_costs(hour_id INTEGER PRIMARY KEY REFERENCES hours(id) ON DELETE CASCADE, rate_cents INTEGER NOT NULL, approved_by TEXT NOT NULL, approved_at TEXT DEFAULT CURRENT_TIMESTAMP)')
    c.executemany('DELETE FROM approved_hour_costs WHERE hour_id=?',[(ident,) for ident,_ in affected])
    for work in {work for _,work in affected}: sync_period(c,work,year,week,u['name'])
  except ValueError: abort(400)
  except RuntimeError: abort(409)
  return jsonify(ok=True)

@app.get('/assignments')
def assignments_read():
 auth('directie','planner','administratie')
 from assignments import overview
 with db() as c: return jsonify(overview(c))
@app.post('/assignments')
def assignments_write():
 from assignments import assign
 return mutate(lambda c,d,u:assign(c,d['person'],d['work'],d['day'],d['planned'],d['expected'],u['name']),('directie','planner'))
@app.get('/hours/people')
def hours_people():
 u=auth()
 with db() as c:
  if u['role']=='uitvoerder':
   return jsonify([dict(r) for r in c.execute("SELECT p.id,p.name FROM people p JOIN record_state s ON s.module='people' AND s.record_id=p.id WHERE s.deleted=0 AND s.archived=0 AND "+employee_filter('p.id')+' ORDER BY p.name',(u['name'],u['name']))])
  return list_records(c,u,'people',['id','name'])

@app.get('/hours/roster')
def hours_roster():
 u=auth()
 with db() as c:
  q='SELECT person,work,day,planned FROM assignments WHERE planned>0'
  args=()
  if u['role']=='uitvoerder':
   q+=' AND work IN (SELECT work FROM work_access WHERE name=?)'; args=(u['name'],)
  if u['role']=='uitvoerder': q+=' AND '+employee_filter('person'); args+=(u['name'],u['name'])
  return jsonify([dict(r) for r in c.execute(q,args)])
@app.post('/assignments/batch')
def assignments_batch():
 from assignments import assign
 return mutate(lambda c,d,u:assign(c,d['person'],d['work'],d['day'],d['planned'],d['expected'],u['name']),('directie','planner'),True)
def invoice_address_snapshot(c,work):
 row=c.execute('SELECT * FROM billing_settings WHERE work=?',(work,)).fetchone()
 return {key:row[key] if row else '' for key in ('invoice_address','invoice_postcode','invoice_city','invoice_contact','invoice_email')}

def check_invoice_draft(c,d,actor):
 ident=d.get('draft_id')
 if ident is None:
  return None
 if type(ident) is not int:
  abort(400)
 row=c.execute(
  'SELECT * FROM invoice_drafts WHERE id=? AND (actor=? OR auto_work IS NOT NULL)',
  (ident,actor)
 ).fetchone()
 if not row:
  abort(404)
 if row['archived'] or row['issued_number']:
  abort(409)
 saved=json.loads(row['payload'])
 if saved!=d.get('expected_draft'):
  abort(409)
 if saved['work']!=d.get('work'):
  abort(409)
 if 'billing_address' in saved and saved['billing_address']!=invoice_address_snapshot(c,saved['work']):
  abort(409,description='Factuuradres gewijzigd; controleer en sla het concept opnieuw op')

 if request.path.endswith('/manual'):
  if saved['type']=='uren':
   abort(409)
  for key in ('type','customer','work','vat','g_percent','term','lines'):
   if saved[key]!=d.get(key):
    abort(409)
 else:
  if saved['type']!='uren':
   abort(409)
  for key in ('year','week','work'):
   if saved[key]!=d.get(key):
    abort(409)
  if 'g_percent' in d and saved['g_percent']!=d['g_percent']: abort(409)
  if 'commercial_lines' in d and saved['lines']!=d['commercial_lines']:
   abort(409)

 from hour_invoice_drafts import assert_current
 assert_current(c,row,d)
 return ident

def complete_invoice_draft(c,ident,number,actor):
 if ident is None:
  return
 changed=c.execute(
  "UPDATE invoice_drafts SET issued_number=?,archived=1 "
  "WHERE id=? AND (actor=? OR auto_work IS NOT NULL) AND archived=0 "
  "AND issued_number IS NULL",
  (number,ident,actor)
 ).rowcount
 if changed!=1:
  abort(409)
 c.execute(
  'INSERT INTO audit(actor,action) VALUES(?,?)',
  (actor,json.dumps({
   'action':'factuurconcept uitgegeven',
   'draft_id':ident,
   'number':number
  }))
 )

@app.get('/invoices/hours-preview')
def invoice_hours_preview():
 auth('directie','administratie')
 from billing import preview
 try:
  work=int(request.args['work']); week=int(request.args['week']); year=int(request.args['year'])
  with db() as c:
   return jsonify(preview(c,work,week,year))
 except (ValueError,TypeError,KeyError,OverflowError): abort(400)

class InvoiceDocumentError(RuntimeError):
 pass

def archive_issued_invoice(c,number):
 from documents import archive
 try:
  archive(c,number)
 except Exception as exc:
  app.logger.exception('Factuur-PDF archiveren mislukt voor %s',number)
  raise InvoiceDocumentError('Factuur-PDF kon niet worden gemaakt. Controleer bedrijfsgegevens en logo. Factuur niet uitgegeven; concept blijft behouden.') from exc

@app.post('/invoices')
def invoice_issue():
 u=auth('directie','administratie'); d=payload()
 from billing import issue,contract_mode
 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   ident=check_invoice_draft(c,d,u['name'])
   if contract_mode(c,d['work'])=='regie':
    if ident is None or not c.execute('SELECT 1 FROM invoice_drafts WHERE id=? AND auto_work=?',(ident,d['work'])).fetchone():
     return jsonify(error='Open het automatisch klaargezette regieconcept voor dit werk en deze week.'),409
   result=issue(c,d['work'],d['week'],u['name'],d['expected_ids'],d.get('year',2027),d.get('commercial_lines'),d.get('g_percent'))
   archive_issued_invoice(c,result['number'])
   complete_invoice_draft(c,ident,result['number'],u['name'])
 except (ValueError,TypeError,KeyError,sqlite3.IntegrityError): abort(400)
 except InvoiceDocumentError as exc: return jsonify(error=str(exc)),409
 except RuntimeError: abort(409)
 return jsonify(result)
@app.post('/invoices/manual')
def manual_invoice_issue():
 u=auth('directie','administratie'); d=payload()
 from manual_invoice import issue_manual
 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   ident=check_invoice_draft(c,d,u['name'])
   if ident is None:
    abort(409,description='Een opgeslagen factuurconcept is verplicht')
   result=issue_manual(c,d,u['name'])
   archive_issued_invoice(c,result['number'])
   complete_invoice_draft(c,ident,result['number'],u['name'])
 except (ValueError,TypeError,KeyError,OverflowError,sqlite3.IntegrityError): abort(400)
 except InvoiceDocumentError as exc: return jsonify(error=str(exc)),409
 except RuntimeError: abort(409)
 return jsonify(result),201

def install_invoice_draft_archive(c):
 columns={
  r[1] for r in c.execute('PRAGMA table_info(invoice_drafts)')
 }
 if 'archived' not in columns:
  c.execute(
   'ALTER TABLE invoice_drafts ADD COLUMN archived '
   'INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1))'
  )

 c.execute('''
  CREATE TRIGGER IF NOT EXISTS invoice_draft_archive_update
  BEFORE UPDATE ON invoice_drafts
  WHEN OLD.archived=1 AND (
   NEW.payload<>OLD.payload
   OR NEW.actor<>OLD.actor
   OR NEW.id<>OLD.id
  )
  BEGIN
   SELECT RAISE(ABORT,'Factuurconcept gearchiveerd');
  END
 ''')

 c.execute('''
  CREATE TRIGGER IF NOT EXISTS invoice_draft_archive_delete
  BEFORE DELETE ON invoice_drafts
  WHEN OLD.archived=1
  BEGIN
   SELECT RAISE(ABORT,'Activeer eerst het factuurconcept');
  END
 ''')


 if 'issued_number' not in columns:
  c.execute(
   'ALTER TABLE invoice_drafts ADD COLUMN issued_number '
   'TEXT REFERENCES invoices(number)'
  )

 c.execute('''
  CREATE UNIQUE INDEX IF NOT EXISTS invoice_draft_issued_number
  ON invoice_drafts(issued_number)
  WHERE issued_number IS NOT NULL
 ''')

 c.execute('''
  CREATE TRIGGER IF NOT EXISTS issued_draft_no_update
  BEFORE UPDATE ON invoice_drafts
  WHEN OLD.issued_number IS NOT NULL
  BEGIN
   SELECT RAISE(ABORT,'Factuurconcept definitief uitgegeven');
  END
 ''')

 c.execute('''
  CREATE TRIGGER IF NOT EXISTS issued_draft_no_delete
  BEFORE DELETE ON invoice_drafts
  WHEN OLD.issued_number IS NOT NULL
  BEGIN
   SELECT RAISE(ABORT,'Factuurconcept definitief uitgegeven');
  END
 ''')

@app.post('/invoices/hours-drafts/sync')
def invoice_hours_drafts_sync():
 u=auth('directie','administratie')
 from hour_invoice_drafts import sync_all
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  return jsonify(warnings=sync_all(c,u['name']))

@app.get('/invoices/drafts')
def invoice_drafts_list():
 u=auth('directie','administratie')
 with db() as c:
  status=request.args.get('status','active')
  if status not in ('active','archived','all'): abort(400)
  sql='SELECT id,payload,archived,issued_number,auto_work FROM invoice_drafts WHERE (actor=? OR auto_work IS NOT NULL)'
  if status!='all':
   sql+=' AND archived='+('1' if status=='archived' else '0')
  sql+=' ORDER BY id DESC'
  return jsonify([
   dict(id=r['id'],archived=r['archived'],issued_number=r['issued_number'],**json.loads(r['payload']),**({'automatic':True} if r['auto_work'] is not None else {}))
   for r in c.execute(sql,(u['name'],))
  ])

@app.post('/invoices/drafts')
def invoice_drafts_save():
 u=auth('directie','administratie'); d=payload()
 kind=d.get('type')
 if kind not in ('uren','regie','termijn','overig'): abort(400)
 work=d.get('work')
 if type(work) is not int: abort(400)
 customer=d.get('customer','')
 if not isinstance(customer,str) or len(customer)>500: abort(400)
 lines=d.get('lines',[])
 if not isinstance(lines,list) or len(lines)>100: abort(400)
 for line in lines:
  if not isinstance(line,dict) or not isinstance(line.get('description'),str) or len(line['description'])>1000: abort(400)
  if line.get('amount') not in ('',None) or any(k in line for k in ('quantity','unit','rate')):
   try:
    from manual_invoice import line_amount
    line_amount(line)
   except (ValueError,TypeError,ArithmeticError): abort(400)
 if d.get('vat') not in ('0','9','21','verlegd'): abort(400)
 if type(d.get('g_percent')) is not int or not 0<=d['g_percent']<=100: abort(400)
 if type(d.get('term')) is not int or not 1<=d['term']<=365: abort(400)
 if type(d.get('week')) is not int or not 1<=d['week']<=53: abort(400)
 if type(d.get('year')) is not int or not 2020<=d['year']<=2100: abort(400)
 clean={key:d[key] for key in ('type','work','customer','lines','vat','g_percent','term','week','year')}
 with db() as c:
  if not c.execute('SELECT 1 FROM works WHERE id=?',(work,)).fetchone(): abort(400)
  if 'billing_address' in d:
   clean['billing_address']=invoice_address_snapshot(c,work)
  if d.get('id') is None:
   ident=c.execute('INSERT INTO invoice_drafts(actor,payload) VALUES(?,?)',(u['name'],json.dumps(clean))).lastrowid
  else:
   if type(d['id']) is not int: abort(400)
   ident=d['id']
   row=c.execute('SELECT * FROM invoice_drafts WHERE id=? AND (actor=? OR auto_work IS NOT NULL) AND archived=0',(ident,u['name'])).fetchone()
   if not row: abort(404)
   if row['auto_work'] is not None:
    if clean!=json.loads(row['payload']): abort(409,description='Automatisch urenconcept; wijzig de bronuren of het tarief')
   elif c.execute("UPDATE invoice_drafts SET payload=?,updated=CURRENT_TIMESTAMP WHERE id=? AND actor=? AND archived=0 AND auto_work IS NULL",(json.dumps(clean),ident,u['name'])).rowcount!=1: abort(404)
  c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],'invoice draft saved '+str(ident)))
 return jsonify(id=ident)

@app.delete('/invoices/drafts/<int:ident>')
def invoice_drafts_delete(ident):
 u=auth('directie','administratie')
 with db() as c:
  if c.execute('DELETE FROM invoice_drafts WHERE id=? AND actor=? AND archived=0 AND auto_work IS NULL',(ident,u['name'])).rowcount!=1: abort(404)
  c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],'invoice draft deleted '+str(ident)))
 return jsonify(ok=True)

def invoice_draft_lifecycle(ident,archived):
 u=auth('directie')
 d=payload()

 if type(d.get('expected_archived')) is not int:
  abort(400)

 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  old=c.execute(
   'SELECT * FROM invoice_drafts WHERE id=? AND actor=? AND auto_work IS NULL',
   (ident,u['name'])
  ).fetchone()

  if not old: abort(404)
  if old['issued_number']: abort(409)
  if old['archived']!=d['expected_archived']: abort(409)
  if old['archived']==archived: abort(409)

  c.execute(
   'UPDATE invoice_drafts SET archived=?,updated=CURRENT_TIMESTAMP WHERE id=?',
   (archived,ident)
  )
  c.execute(
   'INSERT INTO audit(actor,action) VALUES(?,?)',
   (u['name'],json.dumps({
    'action':'factuurconcept archiveren' if archived else 'factuurconcept activeren',
    'id':ident,
    'before':dict(old),
    'archived':archived
   },sort_keys=True))
  )

 return jsonify(ok=True)

@app.post('/invoices/drafts/<int:ident>/archive')
def invoice_draft_archive(ident):
 return invoice_draft_lifecycle(ident,1)

@app.post('/invoices/drafts/<int:ident>/restore')
def invoice_draft_restore(ident):
 return invoice_draft_lifecycle(ident,0)

@app.get('/invoices/branding')
def invoice_branding():
 auth('directie','administratie')
 from company_config import company
 from pathlib import Path
 import base64
 try:
  cfg=company()
 except (OSError,ValueError):
  return jsonify(available=False)
 result={k:cfg.get(k,'') for k in ('name','address','kvk','vat','email','iban','g_iban','phone')}
 result['available']=True
 if cfg.get('logo'):
  try:
   path=Path(cfg['logo'])
   if path.stat().st_size<=1024*1024:
    raw=path.read_bytes()
    mime='image/png' if raw.startswith(b'\x89PNG\r\n\x1a\n') else 'image/jpeg' if raw.startswith(b'\xff\xd8\xff') else None
    if mime: result['logo']='data:'+mime+';base64,'+base64.b64encode(raw).decode('ascii')
  except OSError:
   pass
 return jsonify(result)

@app.get('/invoices')
def invoice_list():
 auth('directie','administratie')
 with db() as c:
  return jsonify([dict(json.loads(r['snapshot']),work=r['work'],issued=r['issued'],credited_by=r['credited_by'],replacement_draft_id=r['replacement_draft_id']) for r in c.execute("""
   SELECT i.snapshot,i.work,i.issued,credit.number AS credited_by,l.replacement_draft_id
   FROM invoices i LEFT JOIN invoice_credits l ON l.original_id=i.id
   LEFT JOIN invoices credit ON credit.id=l.credit_id ORDER BY i.id""")])
@app.get('/works/<int:work>/hours-report.pdf')
def work_hours_report_pdf(work):
 u=auth('directie','administratie','planner','uitvoerder')
 from work_hours_report import report
 start=request.args.get('start',''); end=request.args.get('end','')
 status=request.args.get('status','all')
 try:
  raw_person=request.args.get('person','')
  if raw_person and (not raw_person.isascii() or not raw_person.isdigit() or len(raw_person)>18 or int(raw_person)<=0): raise ValueError('Ongeldige medewerker')
  person=int(raw_person) if raw_person else None
  with db() as c:
   c.execute('BEGIN')
   owner=None
   if not function_permissions(c,u['role'])['hours']['report']: abort(403)
   if u['role']=='uitvoerder':
    from access import allowed
    if not function_permissions(c,u['role'])['hours']['report'] or not screen_permissions(c,u['role'])['hours'] or not allowed(c,u['name'],work): abort(403)
    if person is not None and not employee_permits(c,u['name'],person): abort(403)
    owner=u['name']
   pdf=report(c,work,start,end,status=status,person=person,owner=owner)
 except HTTPException: raise
 except ValueError: return jsonify(error='Kies een geldige periode (maximaal 367 dagen) en urenstatus.'),400
 except LookupError: return jsonify(error='Het gekozen werk bestaat niet.'),404
 except Exception:
  app.logger.exception('Urenrapport PDF mislukt voor werk %s',work)
  return jsonify(error='Urenrapport kon niet worden gemaakt. Laat het serverlogboek controleren.'),500
 return Response(pdf,mimetype='application/pdf',headers={'Content-Disposition':f'attachment; filename="urenrapport-werk-{work}.pdf"','Cache-Control':'no-store'})

@app.post('/invoices/<number>/credit')
def invoice_credit(number):
 u=auth('directie'); d=payload()
 reason=d.get('reason')
 replacement=d.get('replacement',False)
 if not number.isdigit() or not isinstance(reason,str) or not reason.strip() or len(reason)>500 or type(replacement) is not bool: abort(400)
 from datetime import date
 from decimal import Decimal, ROUND_HALF_UP
 def eur(cents):
  return str((Decimal(cents)/100).quantize(Decimal('0.01')))
 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   original=c.execute('SELECT * FROM invoices WHERE number=?',(number,)).fetchone()
   if not original: abort(404)
   s=json.loads(original['snapshot']); ident=original['id']
   if s.get('kind')=='credit' or c.execute('SELECT 1 FROM invoice_credits WHERE original_id=? OR credit_id=?',(ident,ident)).fetchone():
    return jsonify(error='Deze factuur is al gecrediteerd of is zelf een creditnota.'),409
   if c.execute('SELECT 1 FROM payments WHERE invoice_id=?',(ident,)).fetchone():
    return jsonify(error='Er is al een betaling geboekt. Deze factuur vereist afzonderlijke financiële correctie.'),409
   if c.execute('SELECT 1 FROM billing_invoice_links WHERE invoice_id=?',(ident,)).fetchone():
    return jsonify(error='Contractfacturen vereisen een correctie vanuit het contract.'),409
   archive_issued_invoice(c,number)
   seq=c.execute('SELECT COALESCE(MAX(id),0)+1 FROM invoices').fetchone()[0]
   credit_number=f'{date.today().year}{seq:03d}'
   original_lines=s['lines']
   def description(line):
    return line.get('description') or (str(line.get('name','Werkzaamheden'))+' '+str(line.get('day',''))).strip()
   credit={k:s[k] for k in ('customer','vat_regime','term')}
   credit.update({k:s.get(k,'') for k in ('invoice_address','invoice_postcode','invoice_city','invoice_contact','invoice_email')})
   credit.update(number=credit_number,kind='credit',week=None,credit_for=number,credit_reason=reason.strip(),lines=[dict(description=description(line),amount_cents=-line['amount_cents']) for line in original_lines])
   credit.update({k:-s[k] for k in ('net_cents','vat_cents','total_cents','g_cents','regular_cents')})
   new=c.execute('INSERT INTO invoices(number,work,issued,actor,snapshot) VALUES(?,?,?,?,?)',(credit_number,original['work'],str(date.today()),u['name'],json.dumps(credit,ensure_ascii=False))).lastrowid
   draft_id=None
   if replacement:
    draft_lines=[]
    for i,line in enumerate(original_lines):
     desc=description(line)
     if i==0: desc=('Correctie factuur '+number+' — '+desc)[:1000]
     candidate=dict(description=desc,amount=eur(line['amount_cents']),quantity=line.get('quantity',str(line.get('hours',1))),unit=line.get('unit','uur' if 'hours' in line else 'st'),rate=line.get('rate',eur(line.get('rate_cents',line['amount_cents']))))
     from manual_invoice import line_amount
     try: line_amount(candidate)
     except (ValueError,TypeError,ArithmeticError): candidate.update(quantity='1',unit='st',rate=candidate['amount'])
     draft_lines.append(candidate)
    # An hours invoice is corrected commercially; its original approved
    # hours remain linked to the original invoice and cannot be billed twice.
    prior=c.execute('SELECT payload FROM invoice_drafts WHERE issued_number=?',(number,)).fetchone()
    old_draft=json.loads(prior[0]) if prior else {}
    percent=int((Decimal(s['g_cents'])*100/Decimal(s['net_cents'])).quantize(Decimal('1'),rounding=ROUND_HALF_UP)) if s['net_cents'] else 0
    data=dict(type=s['kind'] if s.get('kind') in ('regie','termijn','overig') else 'overig',work=original['work'],customer=s['customer'],lines=draft_lines,vat=s['vat_regime'],g_percent=old_draft.get('g_percent',percent),term=s['term'],year=s.get('year') or date.today().isocalendar().year,week=s.get('week') or date.today().isocalendar().week,billing_address=invoice_address_snapshot(c,original['work']))
    if len(draft_lines)>100: raise ValueError('Te veel factuurregels')
    draft_id=c.execute('INSERT INTO invoice_drafts(actor,payload) VALUES(?,?)',(u['name'],json.dumps(data,ensure_ascii=False))).lastrowid
   c.execute('INSERT INTO invoice_credits(original_id,credit_id,replacement_draft_id,reason,actor) VALUES(?,?,?,?,?)',(ident,new,draft_id,reason.strip(),u['name']))
   archive_issued_invoice(c,credit_number)
   c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],json.dumps(dict(action='factuur gecrediteerd',original=number,credit=credit_number,replacement_draft_id=draft_id,reason=reason.strip()))))
 except InvoiceDocumentError as exc: return jsonify(error=str(exc)),409
 except (ValueError,TypeError,KeyError,sqlite3.IntegrityError): return jsonify(error='Creditnota kon niet worden gemaakt.'),409
 return jsonify(number=credit_number,draft_id=draft_id),201

@app.get('/invoices/<number>/documents/<kind>')
def invoice_document(number,kind):
 auth('directie','administratie')
 from documents import archive,draft
 if kind not in ('invoice','weekstaat','email') or not number.isdigit(): abort(404)
 try:
  with db() as c: data=draft(c,number,include_weekstaat=request.args.get('weekstaat')=='1') if kind=='email' else archive(c,number)[0 if kind=='invoice' else 1]
 except (ValueError,LookupError):
  with db() as c:
   if not c.execute('SELECT 1 FROM invoices WHERE number=?',(number,)).fetchone(): abort(404)
  app.logger.exception('Factuurdocument kon niet worden gemaakt voor %s',number)
  return jsonify(error='Factuurdocument niet beschikbaar. Controleer bedrijfsconfiguratie en serverlogboek.'),503
 except Exception:
  app.logger.exception('Factuurdocument ophalen mislukt voor %s',number)
  return jsonify(error='Factuurdocument niet beschikbaar. Controleer serverlogboek en documentintegriteit.'),503
 ext='eml' if kind=='email' else 'pdf'
 return Response(data,mimetype='message/rfc822' if kind=='email' else 'application/pdf',headers={'Content-Disposition':f'attachment; filename="{kind}-{number}.{ext}"'})
@app.get('/finance/billing-workqueue')
def invoice_work_queue():
 u=auth('directie','administratie')
 from billing_workqueue import work_queue
 with db() as c:
  if u['role']!='directie':
   rights=function_permissions(c,u['role'])
   restriction=c.execute('SELECT denied FROM user_restrictions WHERE name=?',(u['name'],)).fetchone()
   denied=set(json.loads(restriction['denied'])) if restriction else set()
   if not rights['ledger']['view'] or denied.intersection({'finance_ledger','invoice_list','invoice_drafts_list','billing_contracts_read','billing_settings_read','invoice_hours_preview'}): abort(403)
  c.execute('BEGIN')
  return jsonify(work_queue(c))
@app.get('/finance/ledger')
def finance_ledger():
 auth('directie','administratie')
 from finance import ledger
 with db() as c: return jsonify(ledger(c))
@app.get('/finance/project-results')
def finance_project_results():
 auth('directie')
 from finance import project_results
 with db() as c:
  c.execute('BEGIN')
  return jsonify(project_results(c))
@app.get('/finance/dashboard')
def finance_dashboard():
 auth('directie')
 from finance import action_dashboard, planning_forecast, work_progress, dashboard_agenda, dashboard_financial_year, hours_weekly_status, project_results
 from datetime import date
 from rate_levels import init_customer_rates
 with db() as c:
  init_customer_rates(c)
  c.execute('BEGIN')
  result=action_dashboard(c)
  year=date.today().year
  years={year,year+1}
  years.update(r[0] for r in c.execute('SELECT DISTINCT year FROM planning') if 2020<=r[0]<=2100)
  for row in c.execute('SELECT DISTINCT day FROM hours'):
   years.add(date.fromisoformat(row[0]).isocalendar().year)
  years=sorted(y for y in years if 2020<=y<=2100)
  result['forecasts']=[dict(planning_forecast(c,y),work_progress=work_progress(c,y),hours_weekly_status=hours_weekly_status(c,y)) for y in years]
  result['agenda']=dashboard_agenda(c)
  result['project_results']=project_results(c)
  result['financial_years']=[dashboard_financial_year(c,y) for y in years]
  result['expense_tasks']={r['status']:r['n'] for r in c.execute("SELECT status,COUNT(*) AS n FROM expenses WHERE status IN ('submitted','approved') GROUP BY status")}
  return jsonify(result)
@app.post('/finance/payments')
def finance_payment():
 u=auth('directie','administratie'); d=payload()
 from finance import payment
 try:
  with db() as c: payment(c,d['number'],d['reference'],d['day'],d['amount_cents'],d['account'],u['name'])
 except (ValueError,TypeError,KeyError,sqlite3.IntegrityError): abort(400)
 return jsonify(ok=True)
@app.get('/work-access')
def access_read():
 auth('directie')
 with db() as c: return jsonify([dict(r) for r in c.execute('SELECT * FROM work_access ORDER BY name,work')])
@app.post('/work-access')
def access_write():
 from access import set_access
 return mutate(lambda c,d,u:set_access(c,d['name'],d['work'],d['enabled'],u['name']),('directie',))
@app.post('/works/manage')
def manage_work():
 u=auth('directie','administratie'); d=payload()
 name=d.get('name')
 if not isinstance(name,str) or not name.strip() or len(name)>200: abort(400)
 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   if d.get('id') is not None:
    state=records.state(c,'works',d['id'])
    if not state or state['archived'] or d.get('generation',state['generation'])!=state['generation']: abort(409)
   if d.get('id') is None: ident=c.execute('INSERT INTO works(name) VALUES(?)',(name.strip(),)).lastrowid
   else:
    ident=d['id']
    if c.execute('UPDATE works SET name=? WHERE id=? AND name=?',(name.strip(),ident,d.get('expected_name'))).rowcount!=1: abort(409)
   records.event(c,records.state(c,'works',ident)['generation'],u['name'],'add' if d.get('id') is None else 'edit')
   c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],f'work manage {ident}'))
 except sqlite3.IntegrityError: abort(409)
 return jsonify(id=ident)
@app.post('/people/manage')
def manage_person():
 u=auth('directie'); d=payload()
 name=d.get('name')
 if not isinstance(name,str) or not name.strip() or len(name)>200: abort(400)
 import math
 from rate_levels import customer_sell,set_customer_sell,assign_approved_sales,cents
 apply_existing=d.get('assign_existing_sales',False)
 if type(apply_existing) is not bool or (apply_existing and (u['role']!='directie' or 'customer_sell' not in d or d['customer_sell'] is None)): abort(400)
 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   if u['role']=='uitvoerder':
    from employee_scope import read
    rights=function_permissions(c,u['role'])['people']
    scope=read(c,u['name'])
    operation='add' if d.get('id') is None else 'edit'
    if not screen_permissions(c,u['role'])['people'] or not rights['view'] or not rights[operation]: abort(403)
    if c.execute("SELECT 1 FROM user_restrictions WHERE name=? AND EXISTS(SELECT 1 FROM json_each(denied) WHERE value IN ('manage_person','people'))",(u['name'],)).fetchone(): abort(403)
    if 'customer_sell' in d or apply_existing or scope['mode']=='none': abort(403)
    if d.get('id') is not None and (type(d['id']) is not int or not employee_permits(c,u['name'],d['id'])): abort(403)
   if d.get('id') is not None:
    state=records.state(c,'people',d['id'])
    if not state or state['archived'] or d.get('generation',state['generation'])!=state['generation']: abort(409)
   rights=function_permissions(c,u['role'])['people']
   fields=[k for k in ('inkoop','verkoop') if k in d]
   if 'customer_sell' in d:
    if not (rights['customer_sell_view'] and rights['customer_sell_edit']): abort(403)
    if d['customer_sell'] is not None and (type(d['customer_sell']) not in (int,float) or cents(d['customer_sell'])<=0): abort(400)
   for k in fields:
    if not (rights[k+'_view'] and rights[k+'_edit']): abort(403)
    v=d[k]
    if type(v) not in (int,float) or not math.isfinite(v) or v<0: abort(400)
   if d.get('id') is None:
    if u['role']=='directie' and len(fields)!=2: abort(400)
    ident=c.execute('INSERT INTO people(name,inkoop,verkoop) VALUES(?,?,?)',(name.strip(),d.get('inkoop'),d.get('verkoop'))).lastrowid
    if u['role']=='uitvoerder' and scope['mode']=='selected':
     c.execute('INSERT INTO employee_scope_members(name,person) VALUES(?,?)',(u['name'],ident))

   else:
    ident=d['id']; old=d.get('expected')
    if not isinstance(old,dict): abort(400)
    current=c.execute('SELECT name,inkoop,verkoop FROM people WHERE id=?',(ident,)).fetchone()
    if current is None or current['name']!=old.get('name') or any(k not in old or current[k]!=old[k] for k in fields): abort(409)
    c.execute('UPDATE people SET name=?'+''.join(','+k+'=?' for k in fields)+' WHERE id=?',[name.strip()]+[d[k] for k in fields]+[ident])
    if 'inkoop' in fields and current['inkoop']!=d['inkoop']:
     c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],json.dumps({'action':'Inkooptarief medewerker gewijzigd','person':ident,'before':current['inkoop'],'after':d['inkoop']},ensure_ascii=False)))
    if 'verkoop' in fields and current['verkoop']!=d['verkoop']:
     c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],json.dumps({'action':'Opslagtarief medewerker gewijzigd','person':ident,'before':current['verkoop'],'after':d['verkoop']},ensure_ascii=False)))
   assigned=0
   if 'customer_sell' in d:
    before=customer_sell(c,ident)
    if d.get('id') is not None and ('customer_sell' not in old or old['customer_sell']!=before): abort(409)
    set_customer_sell(c,ident,d['customer_sell'],u['name'])
    after=customer_sell(c,ident)
    if before!=after:
     c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],json.dumps({'action':'verkooptarief medewerker gewijzigd','person':ident,'before':before,'after':after},ensure_ascii=False)))
    if apply_existing:
     assigned=assign_approved_sales(c,ident,u['name'])
     c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],json.dumps({'action':'verkooptarief expliciet vastgelegd voor bestaande goedgekeurde uren','person':ident,'rate':after,'count':assigned},ensure_ascii=False)))
     from hour_invoice_drafts import sync_all
     sync_all(c,u['name'])
   records.event(c,records.state(c,'people',ident)['generation'],u['name'],'add' if d.get('id') is None else 'edit')
   c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],f'person manage {ident}'))
 except ValueError: abort(400)
 except sqlite3.IntegrityError: abort(409)
 return jsonify(id=ident,assigned_sales=assigned)
@app.get('/billing/contracts')
def billing_contracts_read():
 auth('directie','administratie')
 with db() as c:
  result=[dict(r) for r in c.execute('SELECT * FROM billing_contracts ORDER BY work')]
  for contract in result:
   contract['terms']=[dict(r) for r in c.execute('SELECT id,sequence,label,basis_points,status FROM billing_milestones WHERE contract_id=? ORDER BY sequence',(contract['id'],))]
   contract['changes']=[dict(r) for r in c.execute('SELECT id,description,amount_cents,status,approved_by,approved_at,archived FROM billing_change_orders WHERE contract_id=? ORDER BY id',(contract['id'],))]
 return jsonify(result)

@app.post('/billing/contracts')
def billing_contracts_write():
 u=auth('directie','administratie')
 from billing_contracts import validate_schedule,money_cents,MODES
 d=payload()
 try:
  work=d['work']; mode=d['mode']; terms=d.get('terms',[])
  if not isinstance(work,int) or isinstance(work,bool) or work<=0 or mode not in MODES: abort(400)
  amount=money_cents(d.get('fixed_price',0))
  if mode=='regie':
   if amount or terms: abort(400)
  else:
   if not amount: abort(400)
   validate_schedule(terms)
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   if not c.execute('SELECT 1 FROM works WHERE id=?',(work,)).fetchone(): abort(404)
   if c.execute('SELECT 1 FROM billing_contracts WHERE work=?',(work,)).fetchone(): abort(409)
   cur=c.execute('INSERT INTO billing_contracts(work,mode,fixed_price_cents) VALUES(?,?,?)',(work,mode,amount))
   for n,t in enumerate(terms,1):
    label=t.get('label','Termijn '+str(n))
    if not isinstance(label,str) or not label.strip() or len(label)>160: abort(400)
    c.execute('INSERT INTO billing_milestones(contract_id,sequence,label,basis_points) VALUES(?,?,?,?)',(cur.lastrowid,n,label.strip(),t['basis_points']))
   from hour_invoice_drafts import sync_all
   sync_all(c,u['name'],work)
   c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],'contract '+str(work)))
 except (ValueError,KeyError,TypeError,OverflowError,sqlite3.IntegrityError): abort(400)
 return jsonify(ok=True),201

def contract_snapshot(c,contract_id):
 row=c.execute(
  'SELECT * FROM billing_contracts WHERE id=?',
  (contract_id,)
 ).fetchone()

 if not row:
  return None

 result=dict(row)
 result['terms']=[
  dict(r) for r in c.execute(
   'SELECT id,sequence,label,basis_points,status '
   'FROM billing_milestones WHERE contract_id=? '
   'ORDER BY sequence',
   (contract_id,)
  )
 ]
 return result

def contract_mutation(contract_id,action):
 from billing_contracts import money_cents,validate_schedule,MODES
 from decimal import InvalidOperation
 u=auth('directie')
 d=payload()

 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   old=c.execute(
    'SELECT * FROM billing_contracts WHERE id=?',
    (contract_id,)
   ).fetchone()

   if not old: abort(404)

   before=contract_snapshot(c,contract_id)
   expected=d['expected']
   if not isinstance(expected,dict): abort(400)

   for field in ('mode','fixed_price_cents','archived'):
    if old[field]!=expected.get(field): abort(409)

   if before['terms']!=expected.get('terms'):
    abort(409)


   if action=='restore':
    if not old['archived']: abort(409)
    c.execute(
     'UPDATE billing_contracts SET archived=0 WHERE id=?',
     (contract_id,)
    )
   else:
    if old['archived']: abort(409)

    for sql,args in (
     (
      'SELECT 1 FROM billing_change_orders WHERE contract_id=?',
      (contract_id,)
     ),
     (
      "SELECT 1 FROM billing_milestones WHERE contract_id=? AND status<>'planned'",
      (contract_id,)
     ),
     (
      'SELECT 1 FROM billing_issued_items WHERE work=?',
      (old['work'],)
     ),
     (
      'SELECT 1 FROM invoices WHERE work=?',
      (old['work'],)
     ),
    ):
     if c.execute(sql,args).fetchone(): abort(409)

    if action=='archive':
     c.execute(
      'UPDATE billing_contracts SET archived=1 WHERE id=?',
      (contract_id,)
     )

    elif action=='delete':
     c.execute(
      'DELETE FROM billing_milestones WHERE contract_id=?',
      (contract_id,)
     )
     c.execute(
      'DELETE FROM billing_contracts WHERE id=?',
      (contract_id,)
     )

    elif action=='edit':
     mode=d['mode']
     amount=money_cents(d['fixed_price'])
     terms=d['terms']

     if mode not in MODES: abort(400)
     if mode=='regie':
      if amount or terms: abort(400)
     else:
      if amount<=0: abort(400)
      validate_schedule(terms)

     c.execute(
      'UPDATE billing_contracts SET mode=?,fixed_price_cents=? WHERE id=?',
      (mode,amount,contract_id)
     )
     c.execute(
      'DELETE FROM billing_milestones WHERE contract_id=?',
      (contract_id,)
     )

     for n,t in enumerate(terms,1):
      label=t.get('label','Termijn '+str(n))
      if not isinstance(label,str) or not label.strip() or len(label)>160:
       abort(400)
      c.execute(
       'INSERT INTO billing_milestones(contract_id,sequence,label,basis_points) VALUES(?,?,?,?)',
       (contract_id,n,label.strip(),t['basis_points'])
      )

   from hour_invoice_drafts import sync_all
   sync_all(c,u['name'],old['work'])
   c.execute(
    'INSERT INTO audit(actor,action) VALUES(?,?)',
    (u['name'],json.dumps({
     'action':'contract '+action,
     'id':contract_id,
     'before':before,
     'after':contract_snapshot(c,contract_id)
    },sort_keys=True))
   )

 except (ValueError,TypeError,KeyError,OverflowError,InvalidOperation): abort(400)
 except sqlite3.IntegrityError: abort(409)
 return jsonify(ok=True)

for contract_action in ('edit','delete','archive','restore'):
 app.add_url_rule(
  '/billing/contracts/<int:contract_id>/'+contract_action,
  endpoint='billing_contract_'+contract_action,
  view_func=lambda contract_id,a=contract_action:contract_mutation(contract_id,a),
  methods=['POST']
 )

@app.post('/billing/contracts/<int:contract_id>/changes')
def billing_change_create(contract_id):
 u=auth('directie','administratie')
 from billing_contracts import money_cents
 d=payload()
 try:
  description=d['description']
  if not isinstance(description,str) or not description.strip() or len(description)>1000: abort(400)
  amount=money_cents(d['amount'])
  if amount<=0: abort(400)
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   contract=c.execute(
    'SELECT archived FROM billing_contracts WHERE id=?',
    (contract_id,)
   ).fetchone()
   if not contract: abort(404)
   if contract['archived']: abort(409)
   c.execute('INSERT INTO billing_change_orders(contract_id,description,amount_cents) VALUES(?,?,?)',(contract_id,description.strip(),amount))
   c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],'meerwerk concept '+str(contract_id)))
 except (ValueError,TypeError,KeyError,OverflowError,sqlite3.IntegrityError): abort(400)
 return jsonify(ok=True),201

def change_draft_mutation(change_id,action):
 from billing_contracts import money_cents
 from decimal import InvalidOperation
 u=auth('directie')
 d=payload()

 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')

   old=c.execute(
    'SELECT * FROM billing_change_orders WHERE id=?',
    (change_id,)
   ).fetchone()

   if not old: abort(404)
   if old['status']!='draft' or old['archived']: abort(409)

   if c.execute(
    "SELECT 1 FROM billing_issued_items WHERE kind='meerwerk' AND source_id=?",
    (change_id,)
   ).fetchone(): abort(409)

   expected=d['expected']
   if not isinstance(expected,dict): abort(400)

   if (
    old['description']!=expected.get('description')
    or old['amount_cents']!=expected.get('amount_cents')
   ): abort(409)

   if action=='edit':
    description=d['description']
    if not isinstance(description,str) or not description.strip() or len(description)>1000: abort(400)
    amount=money_cents(d['amount'])
    if amount<=0: abort(400)

    c.execute(
     "UPDATE billing_change_orders SET description=?,amount_cents=? WHERE id=? AND status='draft'",
     (description.strip(),amount,change_id)
    )
   else:
    c.execute(
     "DELETE FROM billing_change_orders WHERE id=? AND status='draft'",
     (change_id,)
    )

   c.execute(
    'INSERT INTO audit(actor,action) VALUES(?,?)',
    (u['name'],json.dumps({
     'action':'meerwerkconcept '+action,
     'id':change_id,
     'before':dict(old),
     'after':dict(c.execute(
      'SELECT * FROM billing_change_orders WHERE id=?',
      (change_id,)
     ).fetchone()) if action=='edit' else None
    },sort_keys=True))
   )

 except (ValueError,TypeError,KeyError,OverflowError,InvalidOperation): abort(400)
 except sqlite3.IntegrityError: abort(409)
 return jsonify(ok=True)

@app.post('/billing/changes/<int:change_id>/edit')
def billing_change_edit(change_id):
 return change_draft_mutation(change_id,'edit')

@app.post('/billing/changes/<int:change_id>/delete')
def billing_change_delete(change_id):
 return change_draft_mutation(change_id,'delete')

def change_archive_mutation(change_id,archived):
 u=auth('directie')
 d=payload()

 if type(d.get('expected_archived')) is not int:
  abort(400)

 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   old=c.execute(
    'SELECT * FROM billing_change_orders WHERE id=?',
    (change_id,)
   ).fetchone()

   if not old: abort(404)
   if old['status']!='draft': abort(409)
   if old['archived']!=d['expected_archived']: abort(409)
   if old['archived']==archived: abort(409)

   if c.execute(
    "SELECT 1 FROM billing_issued_items WHERE kind='meerwerk' AND source_id=?",
    (change_id,)
   ).fetchone(): abort(409)

   c.execute(
    'UPDATE billing_change_orders SET archived=? WHERE id=?',
    (archived,change_id)
   )

   c.execute(
    'INSERT INTO audit(actor,action) VALUES(?,?)',
    (u['name'],json.dumps({
     'action':'meerwerk archiveren' if archived else 'meerwerk activeren',
     'id':change_id,
     'before':dict(old),
     'archived':archived
    },sort_keys=True))
   )
 except sqlite3.IntegrityError: abort(409)

 return jsonify(ok=True)

@app.post('/billing/changes/<int:change_id>/archive')
def billing_change_archive(change_id):
 return change_archive_mutation(change_id,1)

@app.post('/billing/changes/<int:change_id>/restore')
def billing_change_restore(change_id):
 return change_archive_mutation(change_id,0)

@app.post('/billing/changes/<int:change_id>/approve')
def billing_change_approve(change_id):
 u=auth('directie')
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  cur=c.execute("UPDATE billing_change_orders SET status='approved',approved_by=?,approved_at=CURRENT_TIMESTAMP WHERE id=? AND status='draft' AND archived=0",(u['name'],change_id))
  if cur.rowcount!=1: abort(409)
  c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],'meerwerk goedgekeurd '+str(change_id)))
 return jsonify(ok=True)

@app.post('/billing/milestones/<int:milestone_id>/ready')
def billing_milestone_ready(milestone_id):
 u=auth('directie','administratie')
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  changed=c.execute("UPDATE billing_milestones SET status='ready' WHERE id=? AND status='planned' AND contract_id IN (SELECT id FROM billing_contracts WHERE archived=0)",(milestone_id,))
  if changed.rowcount!=1: abort(409)
  c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],'termijn vrijgegeven '+str(milestone_id)))
 return jsonify(ok=True)

@app.post('/billing/milestones/<int:milestone_id>/reserve')
def billing_milestone_reserve(milestone_id):
 u=auth('directie','administratie')
 from billing_contracts import issue_milestone
 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   result=issue_milestone(c,milestone_id,u['name'])
   c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],'termijn gereserveerd '+str(milestone_id)))
 except ValueError: abort(404)
 except (RuntimeError,sqlite3.IntegrityError): abort(409)
 return jsonify(result),201

@app.post('/billing/changes/<int:change_id>/reserve')
def billing_change_reserve(change_id):
 u=auth('directie','administratie')
 from billing_contracts import issue_change_order
 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   result=issue_change_order(c,change_id,u['name'])
   c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],'meerwerk gereserveerd '+str(change_id)))
 except ValueError: abort(404)
 except (RuntimeError,sqlite3.IntegrityError): abort(409)
 return jsonify(result),201

@app.post('/billing/invoices/<kind>/<int:source_id>')
def billing_invoice_issue(kind,source_id):
 u=auth('directie','administratie')
 from billing_invoice_issue import issue_reserved
 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   result=issue_reserved(c,kind,source_id,u['name'])
 except ValueError: abort(400)
 except (RuntimeError,sqlite3.IntegrityError): abort(409)
 return jsonify(result),201

@app.get('/contacts')
def contacts_read():
 auth('directie','administratie')
 from customer_register import install
 with db() as c:
  install(c)
  return jsonify(contacts=[dict(r) for r in c.execute('SELECT * FROM contacts ORDER BY name,id')],links=[dict(r) for r in c.execute('SELECT * FROM contact_customer_links')],customers=[dict(r) for r in c.execute('SELECT id,name,archived FROM customers ORDER BY name')])

@app.post('/contacts')
def contacts_save():
 u=auth('directie','administratie')
 from customer_register import save_contact_with_company
 d=payload()
 association=d.get('association')
 if association is not None and not isinstance(association,dict): abort(400)
 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   if association is not None and u['role']!='directie':
    restriction=c.execute('SELECT denied FROM user_restrictions WHERE name=?',(u['name'],)).fetchone()
    denied=set(json.loads(restriction['denied'])) if restriction else set()
    required={'contacts_link','customers_contact_save'}
    if association.get('new_customer') is not None: required.add('customers_save')
    if denied.intersection(required): abort(403)
   result=save_contact_with_company(c,d,u['name'])
 except ValueError as exc: return jsonify(error=str(exc)),409
 except (TypeError,sqlite3.IntegrityError): abort(409)
 return jsonify(result)

@app.post('/contacts/link')
def contacts_link():
 u=auth('directie','administratie')
 from customer_register import link_independent_contact
 d=payload()
 if type(d.get('contact')) is not int or type(d.get('customer')) is not int: abort(400)
 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   expected={'expected':d['expected']} if 'expected' in d else {}
   link_independent_contact(c,d['contact'],d['customer'],d.get('function',''),d.get('role','general'),u['name'],**expected)
 except ValueError as exc: return jsonify(error=str(exc)),409
 except (TypeError,sqlite3.IntegrityError): abort(409)
 return jsonify(ok=True)

@app.get('/customers')
def customers_read():
 auth('directie','administratie')
 from customer_register import install
 with db() as c:
  install(c)
  return jsonify(customers=[dict(r) for r in c.execute('SELECT * FROM customers ORDER BY name,id')],links=[dict(r) for r in c.execute('SELECT * FROM customer_works')],contacts=[dict(r) for r in c.execute('SELECT * FROM customer_contacts ORDER BY name,id')])

@app.post('/customers')
def customers_save():
 u=auth('directie','administratie')
 from customer_register import install,save
 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   install(c)
   ident=save(c,payload(),u['name'])
 except (ValueError,TypeError,sqlite3.IntegrityError): abort(409)
 return jsonify(id=ident)

@app.post('/customers/<int:ident>/archive')
def customers_archive(ident):
 u=auth('directie','administratie')
 from customer_register import install,archive
 d=payload()
 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   install(c)
   archive(c,ident,d.get('revision'),d.get('archived'),u['name'])
 except (ValueError,TypeError,sqlite3.IntegrityError): abort(409)
 return jsonify(ok=True)

@app.post('/customers/<int:ident>/contacts')
def customers_contact_save(ident):
 u=auth('directie','administratie')
 from customer_register import install,save_contact
 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   install(c)
   contact=save_contact(c,ident,payload(),u['name'])
 except (ValueError,TypeError,sqlite3.IntegrityError): abort(409)
 return jsonify(id=contact)

@app.post('/customers/link')
def customers_link():
 u=auth('directie','administratie')
 from customer_register import link_work
 d=payload()
 work,customer=d.get('work'),d.get('customer')
 contact=d.get('contact_id')
 if type(work) is not int or type(customer) is not int:
  abort(400)
 if contact is not None and type(contact) is not int:
  abort(400)
 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   link_work(c,work,customer,contact,d.get('expected'),u['name'])
   from hour_invoice_drafts import sync_all
   sync_all(c,u['name'],work)
 except (ValueError,sqlite3.IntegrityError):
  abort(409)
 return jsonify(ok=True)

@app.get('/billing/settings')
def billing_settings_read():
 auth('directie','administratie')
 with db() as c: return jsonify([dict(r) for r in c.execute('SELECT * FROM billing_settings ORDER BY work')])
@app.post('/billing/settings')
def billing_settings_write():
 u=auth('directie','administratie'); d=payload()
 try:
  work=d['work']; customer=d['customer']; g=d['g_percent']; vat=d['vat']; term=d['term']
  if type(work) is not int or not isinstance(customer,str) or not customer.strip() or len(customer)>500 or type(g) is not int or not 0<=g<=100 or vat not in ('verlegd','21','9','0') or type(term) is not int or not 1<=term<=365: abort(400)
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   old=c.execute('SELECT * FROM billing_settings WHERE work=?',(work,)).fetchone()
   if (dict(old) if old else None)!=d.get('expected'): abort(409)
   c.execute('INSERT INTO billing_settings(work,customer,g_percent,vat,term) VALUES(?,?,?,?,?) ON CONFLICT(work) DO UPDATE SET customer=excluded.customer,g_percent=excluded.g_percent,vat=excluded.vat,term=excluded.term',(work,customer.strip(),g,vat,term))
   for field in ('invoice_address','invoice_postcode','invoice_city','invoice_contact','invoice_email'):
    if field in d:
     value=d[field]
     if not isinstance(value,str) or len(value)>500: abort(400)
     c.execute(f'UPDATE billing_settings SET {field}=? WHERE work=?',(value.strip(),work))
   from hour_invoice_drafts import sync_all
   sync_all(c,u['name'],work)
   c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],f'billing settings {work}'))
 except (KeyError,TypeError,sqlite3.IntegrityError): abort(400)
 return jsonify(ok=True)
@app.get('/import/history')
def import_batch_history():
    auth('directie')
    from import_original import import_history
    return jsonify(batches=import_history(DB))

@app.post('/import/rollback')
def import_batch_rollback():
    u=auth('directie')
    from import_original import rollback_batch
    data=request.get_json(silent=True) or {}
    if type(data.get('id')) is not int or data.get('confirm') is not True:
        abort(400)
    try:
        rollback_batch(DB,data['id'],u['name'])
    except (ValueError,sqlite3.IntegrityError,sqlite3.OperationalError):
        return jsonify(error='Terugrol geblokkeerd: batch gewijzigd, gebruikt of niet beschikbaar'),409
    return jsonify(ok=True)

@app.get('/import')
def import_info():
 auth('directie')
 return jsonify(ready=True)
@app.post('/import')
def import_upload():
 u=auth('directie')
 import io,zipfile,hmac,csv,json
 from import_original import run, run_separate
 from itsdangerous import URLSafeTimedSerializer,BadSignature
 kind=request.form.get('kind','legacy')
 if kind not in ('legacy','people','works','planning','customers'): abort(400)
 try: year=int(request.form.get('year','2027'))
 except ValueError: abort(400)
 files=[]
 csv_source=False
 for key in (('personnel','planning') if kind=='legacy' else ('source',)):
  f=request.files.get(key)
  if not f: abort(400)
  csv_source=kind!='legacy' and f.filename.lower().endswith('.csv')
  if not csv_source and not f.filename.lower().endswith('.xlsx'): abort(400)
  raw=f.read(10*1024*1024+1)
  if len(raw)>10*1024*1024: abort(400)
  if not csv_source:
   try:
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
     if len(z.infolist())>2000 or sum(i.file_size for i in z.infolist())>30*1024*1024: abort(400)
   except zipfile.BadZipFile: abort(400)
  files.append(raw)
 try:
  mapping=json.loads(request.form.get('mapping','{}'))
  if not isinstance(mapping,dict) or any(not isinstance(v,str) for v in mapping.values()) or (mapping and not csv_source): abort(400)
 except ValueError: abort(400)
 digest=json.dumps(mapping,sort_keys=True)+':'+kind+':'+str(csv_source)+':'+str(year)+':'+':'.join(hashlib.sha256(raw).hexdigest() for raw in files)
 # Bind confirmation to the authenticated session and exact uploaded bytes.
 signer=URLSafeTimedSerializer(tokenhash(),salt='ftd-import-v1')
 apply=request.form.get('apply')=='1'
 if apply:
  try:
   if not hmac.compare_digest(signer.loads(request.form.get('confirmation',''),max_age=600),digest): abort(409)
  except BadSignature: abort(409)
 try:
  result=run(DB,io.BytesIO(files[0]),io.BytesIO(files[1]),apply) if kind=='legacy' else run_separate(DB,io.BytesIO(files[0]),kind,year,apply,u['name'],csv_source=csv_source,mapping=mapping)
 except (ValueError,KeyError,IndexError,TypeError,sqlite3.IntegrityError,zipfile.BadZipFile,csv.Error):
  return jsonify(error='Bestandsindeling of gegevens ongeldig; niets opgeslagen'),400
 return jsonify(counts=result,applied=apply,confirmation=None if apply else signer.dumps(digest))
@app.post('/account/display-name')
def account_display_name():
 u=auth(); d=payload(); value=d.get('display_name')
 if not isinstance(value,str) or not value.strip() or len(value.strip())>128: abort(400)
 with db() as c:
  c.execute('UPDATE users SET display_name=? WHERE name=?',(value.strip(),u['name']))
  c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],'account display name changed'))
 return jsonify(ok=True,display_name=value.strip())

@app.get('/users/manage')
def users_list():
 auth('directie')
 with db() as c: return jsonify([dict(r) for r in c.execute('SELECT name,COALESCE(display_name,name) display_name,role,active FROM users ORDER BY name')])
@app.route('/users/<name>/lifecycle/<action>',methods=['GET','POST'])
def user_lifecycle(name,action):
 u=auth('directie')
 if action not in ('archive','activate','history'): abort(404)
 if (action=='history')!=(request.method=='GET'): abort(405)
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  target=c.execute('SELECT role,active FROM users WHERE name=?',(name,)).fetchone()
  if not target: abort(404)
  if target['role']=='directie': abort(403)
  if action=='history':
   return jsonify([dict(r) for r in c.execute(
    'SELECT actor,action,stamp FROM audit WHERE action IN (?,?,?,?) ORDER BY id DESC',
    ('account beheer '+name,'rechten gewijzigd '+name,
     'account archive '+name,'account activate '+name))])
  expected=payload().get('expected_active')
  if type(expected) is not bool: abort(400)
  if bool(target['active'])!=expected: abort(409)
  active=int(action=='activate')
  if active==target['active']: abort(409)
  c.execute('UPDATE users SET active=? WHERE name=?',(active,name))
  c.execute('DELETE FROM sessions WHERE name=?',(name,))
  c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',
   (u['name'],'account '+action+' '+name))
 return jsonify(ok=True,active=bool(active))

@app.post('/users/manage')
def users_manage():
 u=auth('directie'); d=payload()
 name=d.get('name'); role=d.get('role'); pw=d.get('password',''); active=d.get('active',True); display_name=d.get('display_name',name)
 if isinstance(name,str): name=name.strip()
 if isinstance(display_name,str): display_name=display_name.strip()
 rights=d.get('rights')
 if not isinstance(display_name,str) or not display_name or len(display_name)>128 or not isinstance(name,str) or not name.strip() or len(name)>128 or role not in ('planner','administratie','uitvoerder') or type(active) is not bool or not isinstance(pw,str) or (pw and not 14<=len(pw)<=1024): abort(400)
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  old=c.execute('SELECT role FROM users WHERE name=?',(name,)).fetchone()
  if old and old['role']=='directie': abort(403)
  if d.get('create') and old: return jsonify(error='Gebruikersnaam bestaat al'),409
  if not old:
   if not pw: return jsonify(error='Wachtwoord verplicht voor nieuw account'),400
   c.execute('INSERT INTO users(name,password,role,active,display_name) VALUES(?,?,?,?,?)',(name,generate_password_hash(pw),role,int(active),display_name))
  else:
   c.execute('UPDATE users SET role=?,active=?,display_name=? WHERE name=?',(role,int(active),display_name,name))
   if pw: c.execute('UPDATE users SET password=? WHERE name=?',(generate_password_hash(pw),name))
  if rights is not None:
   if not isinstance(rights,dict): abort(400)
   denied=rights.get('denied'); person=rights.get('person'); works=rights.get('works')
   if not isinstance(denied,list) or any(not isinstance(x,str) or x not in RESTRICTABLE for x in denied) or not isinstance(works,list) or any(type(x) is not int for x in works): abort(400)
   from employee_scope import save
   scope=rights.get('employee_scope',{'mode':'selected' if person is not None else 'none','people':[person] if person is not None else []})
   if not isinstance(scope,dict): abort(400)
   try: save(c,name,scope.get('mode') if role=='uitvoerder' else 'none',scope.get('people',[]) if role=='uitvoerder' else [])
   except ValueError: abort(400)
   if person is not None and (role!='uitvoerder' or type(person) is not int or not c.execute('SELECT id FROM people WHERE id=?',(person,)).fetchone()): abort(400)
   if role!='uitvoerder' and works: abort(400)
   if any(not c.execute('SELECT id FROM works WHERE id=?',(w,)).fetchone() for w in works): abort(400)
   c.execute('INSERT INTO user_restrictions VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET denied=excluded.denied,person=excluded.person',(name,json.dumps(sorted(set(denied))),person))
   c.execute('DELETE FROM work_access WHERE name=?',(name,))
   c.executemany('INSERT INTO work_access(name,work) VALUES(?,?)',[(name,w) for w in sorted(set(works))])
  c.execute('DELETE FROM sessions WHERE name=?',(name,))
  c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],'account beheer '+name))
 return jsonify(ok=True)
RESTRICTABLE={'customers_save','customers_archive','customers_contact_save','customers_link','contacts_read','contacts_save','contacts_link','delete_planning_record','delete_assignment_record','delete_hour_record','planning','plan_write','plan_batch','assignments_read','assignments_write','assignments_batch','hours_read','hours_write','hours_batch','week_read','hours_roster','approve','invoice_issue','manual_invoice_issue','invoice_list','invoice_document','finance_ledger','finance_payment','billing_settings_read','billing_settings_write','billing_contracts_read','billing_contracts_write','billing_change_create','billing_change_approve','billing_milestone_ready','billing_milestone_reserve','billing_change_reserve','billing_invoice_issue','manage_work'}
RESTRICTABLE.update(
 module+'_lifecycle_'+action
 for module in ('planning','assignments','hours')
 for action in ('archive','restore','archive_view')
)

RESTRICTABLE.update({
 'billing_change_edit','billing_change_delete',
 'billing_change_archive','billing_change_restore'
})

RESTRICTABLE.update(
 'billing_contract_'+action
 for action in ('edit','delete','archive','restore')
)

RESTRICTABLE.update({
 'invoice_draft_archive','invoice_draft_restore','invoice_hours_drafts_sync','invoice_work_queue'
})

@app.get('/users/rights')
def user_rights_read():
 auth('directie')
 from employee_scope import read
 with db() as c: return jsonify([{'name':r['name'],'denied':json.loads(r['denied']),'person':r['person'],'employee_scope':read(c,r['name'])} for r in c.execute('SELECT * FROM user_restrictions')])
@app.post('/users/rights')
def user_rights_write():
 u=auth('directie'); d=payload(); name=d.get('name'); denied=d.get('denied'); person=d.get('person')
 if not isinstance(name,str) or not isinstance(denied,list) or any(not isinstance(x,str) or x not in RESTRICTABLE for x in denied) or (person is not None and type(person) is not int): abort(400)
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  target=c.execute('SELECT role FROM users WHERE name=?',(name,)).fetchone()
  if not target or target['role']=='directie': abort(403)
  if person is not None and (target['role']!='uitvoerder' or not c.execute('SELECT id FROM people WHERE id=?',(person,)).fetchone()): abort(400)
  from employee_scope import save
  scope=d.get('employee_scope',{'mode':'selected' if person is not None else 'none','people':[person] if person is not None else []})
  if not isinstance(scope,dict): abort(400)
  try: save(c,name,scope.get('mode') if target['role']=='uitvoerder' else 'none',scope.get('people',[]) if target['role']=='uitvoerder' else [])
  except ValueError: abort(400)
  c.execute('INSERT INTO user_restrictions VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET denied=excluded.denied,person=excluded.person',(name,json.dumps(sorted(set(denied))),person))
  c.execute('DELETE FROM sessions WHERE name=?',(name,))
  c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(u['name'],'rechten gewijzigd '+name))
 return jsonify(ok=True)
from expenses import register as register_expenses
register_expenses(app,db,auth,payload)

RESTRICTABLE.update({'people','manage_person','work_hours_report_pdf'})
RESTRICTABLE.update({
 'expenses_read','expenses_save','expenses_receipt_write','expenses_ocr',
 'expenses_receipt_read','expenses_submit','expenses_review',
 'expenses_paid','expenses_totals'
})

if __name__=='__main__':
 import argparse,getpass
 p=argparse.ArgumentParser(); p.add_argument('--user'); p.add_argument('--role',choices=['directie','planner','administratie','uitvoerder']); a=p.parse_args(); init()
 if a.user:
  if not a.role: p.error('--role required')
  pw=getpass.getpass('Password: ')
  if len(pw)<14: p.error('Minimum 14 characters')
  with db() as c: c.execute('INSERT INTO users(name,password,role) VALUES(?,?,?)',(a.user,generate_password_hash(pw),a.role))
 else: app.run(host='127.0.0.1',port=8765,debug=False)
