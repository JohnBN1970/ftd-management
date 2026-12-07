# FTD Management vrijgave

Een merge naar `main` start de repositorytests. **FTD controlled deployment** start via handmatige dispatch en de uitroljob staat uit. Gebruik handmatige preflight uitsluitend om de VPS-toegang en service te controleren.

1. Leg de goedgekeurde kandidaat-SHA en de werkelijk actieve productie-SHA vast. Controleer de groene workflows op de kandidaat, vrije schijfruimte en bevestigde rechten om de service opnieuw te starten.
2. Verifieer het actuele databasepad via de serviceconfiguratie. De meegeleverde unit gebruikt `/srv/ftd/data/ftd.sqlite`. Het uitgeschakelde deployscript noemt een bestand onder de applicatiecheckout en is daardoor ongeschikt voor de back-up van de actieve database. Gebruik een consistente SQLite-back-up via de backup-API zoals in `deploy/backup.py`. Borg de configuratie, verifieer de integriteit en beproef herstel op een kopie.
3. Vraag afzonderlijke vrijgave voor productie met de kandidaat-SHA, het herstelpunt en de geverifieerde controle-uitkomsten. Gebruik na vrijgave de afgesproken releaseprocedure voor die exacte SHA.
4. Controleer na de release de actieve SHA, service en `/health`. Controleer in de applicatie de planning over de jaargrens, de archiefhistorie, de factuurstatus en de financiële rechten. Leg vóór de release vast hoe applicatie en databasestatus samen worden hersteld als de controle mislukt.
