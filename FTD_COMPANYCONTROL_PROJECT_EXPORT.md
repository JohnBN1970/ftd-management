# FTD → CompanyControl: projectinventaris

Onderdeel van [CompanyControl #2457](https://github.com/JohnBN1970/brebo-office/issues/2457).
Dit is de eenmalige, alleen-lezen broninventaris voor gecontroleerde projectoverdracht.
FTD blijft de bron van geschreven uren en bestaande facturen.

## Uitvoeren

Gebruik alleen de bevoegde FTD-serverconsole met leesrechten op de actuele
SQLite-database. Gebruik een vooraf vastgelegde, unieke en blijvende broninstantie
voor deze FTD-database (ook bij vervolgexports). Voer uitsluitend de gereviewde
scriptversie uit, met een werkelijk bestaande database. Voorbeeld:

```sh
umask 077
python3 server/companycontrol_project_export.py --database /pad/naar/ftd.sqlite \
  --source-instance '<vastgelegde-ftd-bronidentiteit>' > ftd-projects.json
```

Vervang beide voorbeeldwaarden. Bewaar het JSON-bestand privé; geen publieke
GitHub-issue, log, artifact of gedeelde map. Controleer exitcode en project_count.
Er wordt geen schema geïnitialiseerd en geen bronrecord geschreven. De export
bevat actieve en gearchiveerde werken, hun generation (ID-hergebruik), en
optioneel uitsluitend de klant-ID, naam en archiefstatus. Geen tarieven,
contactgegevens, facturen of uren. De klantbron kan expliciet onbekend zijn.

## Contract v1

`schema`: ftd-project-export/v1, `source_instance`: stabiele bronidentiteit,
`exported_at`: UTC, `project_count`: exact aantal regels, `projects`: lijst met
`id`, `generation`, `name`, `archived`, `customer` (null of id/name/archived).
`customer_source_available` onderscheidt ontbrekende bron van ontbrekende link.

Doelidentiteit is broninstantie + id + generation. Naam is nooit een
automatische match. Geen verwijdering in CompanyControl wegens ontbrekende
bronregel. Gearchiveerde werken nooit stilzwijgend activeren. Geen factuuradres
als uitvoeringsadres gebruiken. De CompanyControl-importpreview, gecontroleerde
projectcreatie, koppelingen, machineauthenticatie en automatische urenuitwisseling
zijn afzonderlijke vervolgonderdelen. Dit script publiceert geen HTTP-endpoint.

Test: `cd server && python -m unittest -v test_companycontrol_project_export`.
Bestaande FTD-serverregressies ontdekken deze tests automatisch.
