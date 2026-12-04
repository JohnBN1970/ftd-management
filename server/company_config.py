import os,json
from pathlib import Path

def company():
    path=Path(os.environ.get("FTD_COMPANY_CONFIG","/srv/ftd/data/company.json"))
    data=json.loads(path.read_text(encoding="utf-8"))
    required=("name","address","kvk","vat","email","iban","g_iban")
    if any(not isinstance(data.get(k),str) or not data[k].strip() for k in required):
        raise ValueError("Bedrijfsconfiguratie onvolledig")
    return data
