import sqlite3
import unittest
from employee_scope import install, read, save, permits

class EmployeeScopeTests(unittest.TestCase):
 def test_employee_scope(self):
  c=sqlite3.connect(':memory:')
  c.executescript("PRAGMA foreign_keys=ON; CREATE TABLE users(name TEXT PRIMARY KEY,role TEXT); CREATE TABLE people(id INTEGER PRIMARY KEY); CREATE TABLE user_restrictions(name TEXT,person INTEGER); INSERT INTO users VALUES('tomasz','uitvoerder'),('other','uitvoerder'); INSERT INTO people VALUES(1),(2),(3); INSERT INTO user_restrictions VALUES('tomasz',1);")
  install(c)
  assert read(c,'tomasz')==dict(mode='selected',people=[1])
  assert permits(c,'tomasz',1)
  assert not permits(c,'tomasz',2)
  assert not permits(c,'other',1)
  save(c,'tomasz','selected',[1,2])
  assert permits(c,'tomasz',2)
  assert not permits(c,'tomasz',3)
  install(c)
  assert read(c,'tomasz')==dict(mode='selected',people=[1,2])
  save(c,'tomasz','all',[])
  c.execute('INSERT INTO people VALUES(4)')
  assert permits(c,'tomasz',4)
  save(c,'tomasz','none',[])
  assert not permits(c,'tomasz',1)
  with self.assertRaises(ValueError): save(c,'tomasz','selected',[999])
  assert read(c,'tomasz')==dict(mode='none',people=[])
