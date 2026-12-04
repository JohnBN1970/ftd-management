import tkinter as tk
from tkinter import ttk,simpledialog,messagebox
import client
from api import API
from financial_ui import show_finance
from finance_actions import issue_invoice,register_payment

client.API=API
class Management(client.Client):
    def menu(self):
        super().menu()
        if self.role in ('directie','administratie'):
            bar=ttk.Frame(self.root,padding=6)
            bar.pack(fill='x',before=self.body)
            for label,path in [('Facturen','/invoices'),('Debiteuren','/finance/ledger')]:
                ttk.Button(bar,text=label,command=lambda p=path:show_finance(self,p)).pack(side='left')
            if self.role=='directie':
                ttk.Button(bar,text='Dashboard',command=lambda:show_finance(self,'/finance/dashboard')).pack(side='left')
            ttk.Button(bar,text='Factuur maken',command=lambda:issue_invoice(self)).pack(side='left')
            ttk.Button(bar,text='Betaling boeken',command=lambda:register_payment(self)).pack(side='left')
    def edit_hours(self):
        try:
            person=self.choose('/people','Medewerker kiezen')
            if person is None:return
            work=self.choose('/works','Werk kiezen')
            if work is None:return
            day=simpledialog.askstring('Manuren','Datum (JJJJ-MM-DD)')
            if not day:return
            old=next((r for r in self.api.call('/hours') if r['person']==person and r['work']==work and r['day']==day),None)
            if old and old['status']!='open':
                messagebox.showwarning('Manuren','Uren zijn afgesloten')
                return
            hours=simpledialog.askfloat('Manuren','Uren',initialvalue=old['hours'] if old else 0,minvalue=0,maxvalue=24)
            if hours is not None:self.submit('/hours',dict(person=person,work=work,day=day,hours=hours,expected=old['hours'] if old else None),'/hours')
        except Exception as e:messagebox.showerror('Manuren',str(e))
if __name__=='__main__':
    root=tk.Tk()
    Management(root)
    root.mainloop()
