import sqlite3
from access import allowed,set_access
c=sqlite3.connect(':memory:')
c.executescript("CREATE TABLE users(name,role,active); CREATE TABLE works(id); CREATE TABLE assignments(work,person,planned); CREATE TABLE work_access(name,work,PRIMARY KEY(name,work)); CREATE TABLE audit(actor,action); INSERT INTO users VALUES('u','uitvoerder',1); INSERT INTO works VALUES(1),(2); INSERT INTO assignments VALUES(1,10,8),(2,20,8);")
assert not allowed(c,'u',1)
set_access(c,'u',1,True,'directie')
assert allowed(c,'u',1,10) and not allowed(c,'u',1,20) and not allowed(c,'u',2,20)
set_access(c,'u',1,False,'directie')
assert not allowed(c,'u',1,10)
assert c.execute('SELECT count(*) FROM audit').fetchone()[0]==2
print('PASS access grant/revoke and person scope')
