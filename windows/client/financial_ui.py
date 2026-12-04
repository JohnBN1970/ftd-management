from tkinter import ttk, messagebox, filedialog, simpledialog
from pathlib import Path

def show_finance(client, path):
    try:
        data=client.api.call(path)
        for w in client.body.winfo_children(): w.destroy()
        rows=data if isinstance(data,list) else [data]
        if path=='/invoices':
            def download(kind):
                try:
                    sel=tree.selection()
                    if not sel: return
                    number=rows[int(sel[0])]['number']
                    ext='.eml' if kind=='email' else '.pdf'
                    target=filedialog.asksaveasfilename(initialfile=f'{kind}-{number}{ext}',defaultextension=ext)
                    if target: Path(target).write_bytes(client.api.download(number,kind))
                except Exception as e: messagebox.showerror('Download',str(e))
            for label,kind in [('Factuur PDF','invoice'),('Weekstaat PDF','weekstaat'),('E-mailconcept','email')]:
                ttk.Button(client.body,text=label,command=lambda k=kind:download(k)).pack(anchor='w')
        if not rows:
            ttk.Label(client.body,text='Geen gegevens').pack()
            return
        cols=[k for k in rows[0] if k!='lines']
        tree=ttk.Treeview(client.body,columns=cols,show='headings')
        for k in cols:
            tree.heading(k,text=k.replace('_cents',' (EUR)'))
            tree.column(k,width=120)
        for i,row in enumerate(rows):
            tree.insert('','end',iid=str(i),values=[f"{row[k]/100:.2f}" if k.endswith('_cents') else row.get(k,'') for k in cols])
        tree.pack(fill='both',expand=True)
    except Exception as e: messagebox.showerror('Financieel overzicht',str(e))
