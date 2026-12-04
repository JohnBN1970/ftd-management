import tkinter as tk
from tkinter import ttk,messagebox,simpledialog,filedialog
from api import API

class Client:
    def __init__(self,root):
        self.root=root; root.title('FTD Management 2027'); root.geometry('1000x650'); self.login()
    def clear(self):
        for w in self.root.winfo_children(): w.destroy()
        tk.Label(self.root,text='FTD MANAGEMENT 2027',bg='#BD2393',fg='white',font=('Arial',22,'bold'),pady=16).pack(fill='x')
    def login(self):
        self.clear(); self.api=None; self.excel_snapshot=None; self.excel_path=None
        f=ttk.Frame(self.root,padding=25); f.pack()
        fields=[]
        for label,secret in [('Gebruiker',False),('Wachtwoord',True)]:
            ttk.Label(f,text=label).pack(anchor='w'); e=ttk.Entry(f,width=48,show='*' if secret else ''); e.pack(pady=5); fields.append(e)
        def enter():
            try:
                self.api=API(); result=self.api.call('/login',{'name':fields[0].get(),'password':fields[1].get()}); self.api.token=result['token']; self.role=result['role']; self.menu()
            except Exception as e: fields[1].delete(0,'end'); messagebox.showerror('Aanmelding',str(e))
        ttk.Button(f,text='Aanmelden',command=enter).pack(pady=10)
    def menu(self):
        self.clear(); bar=ttk.Frame(self.root,padding=8); bar.pack(fill='x'); ttk.Label(bar,text=self.role).pack(side='left')
        for label,path,roles in [('Werken','/works',None),('Medewerkers','/people',None),('Jaarplanning','/planning',('planner','directie','administratie')),('Weekinzet','/assignments',('planner','directie','administratie')),('Manuren','/hours',None)]:
            if roles is None or self.role in roles: ttk.Button(bar,text=label,command=lambda p=path:self.show(p)).pack(side='left',padx=4)
        ttk.Button(bar,text='Afmelden',command=self.logout).pack(side='right'); self.body=ttk.Frame(self.root,padding=12); self.body.pack(fill='both',expand=True)
    def logout(self):
        try: self.api.call('/logout',{})
        except Exception: messagebox.showwarning('Afmelden','Lokale sessie gesloten; server niet bereikbaar.')
        self.login()
    def show(self,path):
        try:
            rows=self.api.call(path)
            if path in ('/planning','/hours','/assignments'):
                works={r['id']:r['name'] for r in self.api.call('/works')}; people={r['id']:r['name'] for r in self.api.call('/people')} if path in ('/hours','/assignments') else {}
                for r in rows:
                    r['work']=works.get(r['work'],r['work'])
                    if 'person' in r:r['person']=people.get(r['person'],r['person'])
            for w in self.body.winfo_children(): w.destroy()
            if path=='/planning' and self.role in ('directie','planner'):
                for label,cmd in [('Planning wijzigen',self.edit_plan),('Excel exporteren',self.excel_export),('Excel wijzigingen opslaan',self.excel_import)]: ttk.Button(self.body,text=label,command=cmd).pack(anchor='w')
            if path=='/hours' and self.role in ('directie','administratie','uitvoerder'): ttk.Button(self.body,text='Uren invoeren',command=self.edit_hours).pack(anchor='w')
            if path=='/assignments' and self.role in ('directie','planner'): ttk.Button(self.body,text='Inzet wijzigen',command=self.edit_assignment).pack(anchor='w')
            if not rows: ttk.Label(self.body,text='Geen gegevens').pack(); return
            cols=list(rows[0]); tree=ttk.Treeview(self.body,columns=cols,show='headings'); scroll=ttk.Scrollbar(self.body,command=tree.yview); tree.configure(yscrollcommand=scroll.set); scroll.pack(side='right',fill='y'); tree.pack(fill='both',expand=True)
            for c in cols: tree.heading(c,text=c); tree.column(c,width=120)
            for r in rows: tree.insert('', 'end',values=[r.get(c,'') for c in cols])
            if path=='/hours' and self.role in ('directie','administratie'):
                def approve():
                    selected=tree.selection()
                    if selected and messagebox.askyesno('Goedkeuren','Geselecteerde uren goedkeuren?'): self.submit('/approve/'+str(tree.item(selected[0])['values'][cols.index('id')]),{},path)
                ttk.Button(self.body,text='Selectie goedkeuren',command=approve).pack(anchor='w')
        except Exception as e: messagebox.showerror('Gegevens ophalen',str(e))
    def submit(self,path,data,refresh):
        try: self.api.call(path,data); self.show(refresh)
        except Exception as e: messagebox.showerror('Opslaan',str(e))
    def choose(self,path,title):
        rows=self.api.call(path)
        if not rows:return None
        win=tk.Toplevel(self.root); win.title(title); win.transient(self.root); win.grab_set()
        box=tk.Listbox(win,width=85,height=18); box.pack(fill='both',expand=True)
        for r in rows:box.insert('end',r['name'])
        result=[]
        def accept():
            if box.curselection():result.append(rows[box.curselection()[0]]['id']); win.destroy()
        ttk.Button(win,text='Selecteren',command=accept).pack(); self.root.wait_window(win)
        return result[0] if result else None
    def excel_export(self):
        from excel_bridge import export_plan
        path=filedialog.asksaveasfilename(defaultextension='.xlsx',filetypes=[('Excel','*.xlsx')])
        if not path:return
        try:self.excel_snapshot=export_plan(self.api,path); self.excel_path=path; messagebox.showinfo('Excel','Wijzig en bewaar het bestand in Excel.')
        except Exception as e:messagebox.showerror('Excel',str(e))
    def excel_import(self):
        from excel_bridge import changes
        try:
            if self.excel_snapshot is None:raise ValueError('Exporteer eerst de planning')
            rows=changes(self.excel_path,*self.excel_snapshot)
            if rows and messagebox.askyesno('Excel',f'{len(rows)} wijzigingen centraal opslaan?'):
                self.api.call('/planning/batch',rows); self.excel_snapshot=None; self.show('/planning')
        except Exception as e:messagebox.showerror('Excel',str(e))
    def edit_plan(self):
        try:
            work=self.choose('/works','Werk kiezen')
            if work is None:return
            week=simpledialog.askinteger('Planning','Week',minvalue=1,maxvalue=52)
            if week is None:return
            old=next((r['count'] for r in self.api.call('/planning') if r['work']==work and r['week']==week),None)
            count=simpledialog.askfloat('Planning','Aantal monteurs',initialvalue=old or 0,minvalue=0)
            if count is not None:self.submit('/planning',dict(work=work,week=week,count=count,expected=old),'/planning')
        except Exception as e:messagebox.showerror('Planning',str(e))
    def edit_assignment(self):
        try:
            person=self.choose('/people','Medewerker kiezen')
            if person is None:return
            work=self.choose('/works','Werk kiezen')
            if work is None:return
            day=simpledialog.askstring('Weekinzet','Datum (JJJJ-MM-DD)')
            if not day:return
            old=next((r for r in self.api.call('/assignments') if r['person']==person and r['work']==work and r['day']==day),{})
            planned=simpledialog.askfloat('Weekinzet','Geplande uren',initialvalue=old.get('planned',0),minvalue=0,maxvalue=24)
            if planned is not None:self.submit('/assignments',dict(person=person,work=work,day=day,planned=planned,expected=old.get('revision',0)),'/assignments')
        except Exception as e:messagebox.showerror('Weekinzet',str(e))
    def edit_hours(self):
        raise NotImplementedError('Start via main.py')
