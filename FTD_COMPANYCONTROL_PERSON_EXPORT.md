# FTD medewerkersinventaris voor CompanyControl

Alleen voor een bevoegde operator op de bestaande FTD-server. Zelfde stabiele broninstantie als FTD-projectexport en urenfeed. Het contract ftd-person-export/v1 bevat uitsluitend bron-ID, generation, naam en archiefstatus; geen tarieven, adressen, contactgegevens, accounts of uren. Gelijke namen zijn geen gelijkwaardige identiteit.

Voer na review uit op een bevoegde serverconsole met leesrechten, bijvoorbeeld:

```sh
umask 077
python3 server/companycontrol_person_export.py --database /pad/naar/ftd.sqlite --source-instance '<vastgelegde-ftd-bronidentiteit>' > ftd-people.json
```

Vervang beide voorbeeldwaarden. Bewaar het JSON-bestand privé buiten de webroot en Git; controleer exitcode en person_count. Verwijder het na de gecontroleerde overdracht volgens het bewaarbeleid. Een hergebruikt FTD-ID heeft een andere generation en vereist nieuwe beoordeling; geen automatische naam-match, geen automatische accounts, toegang, OnSite-activering of teamtoewijzing. CompanyControl blijft de canonieke medewerkeradministratie. Geen live gegevens in CI en geen productie-uitrol bij deze bronwijziging.
