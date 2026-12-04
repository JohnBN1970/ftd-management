import json
import urllib.request
from urllib.parse import urlparse

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

class API:
    def __init__(self,base='https://uren.funderingtotdakwerk.nl'):
        u=urlparse(base)
        if u.scheme!='https' or not u.hostname or u.username or u.password or u.query or u.fragment:
            raise ValueError('Geldig HTTPS-adres verplicht')
        self.base=base.rstrip('/')
        self.token=None
        self.opener=urllib.request.build_opener(NoRedirect())
    def request(self,path,data=None,accept='application/json'):
        if not path.startswith('/') or path.startswith('//'):
            raise ValueError('Ongeldig API-pad')
        headers={'Accept':accept}
        if self.token:
            headers['Authorization']='Bearer '+self.token
        if data is not None:
            headers['Content-Type']='application/json'
        req=urllib.request.Request(self.base+path,data=None if data is None else json.dumps(data).encode(),headers=headers)
        return self.opener.open(req,timeout=30)
    def call(self,path,data=None):
        with self.request(path,data) as r:
            return json.load(r)
    def download(self,number,kind):
        if not str(number).isdigit() or kind not in ('invoice','weekstaat','email'):
            raise ValueError('Ongeldig document')
        mime='message/rfc822' if kind=='email' else 'application/pdf'
        with self.request(f'/invoices/{number}/documents/{kind}',accept=mime) as r:
            if r.headers.get_content_type()!=mime:
                raise ValueError('Onverwacht documenttype')
            data=r.read(50*1024*1024+1)
            if len(data)>50*1024*1024:
                raise ValueError('Document te groot')
            return data
    def save_hours(self,person,work,day,hours,expected):
        return self.call('/hours',dict(person=person,work=work,day=day,hours=hours,expected=expected))
