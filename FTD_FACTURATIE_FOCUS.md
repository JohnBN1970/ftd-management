# FTD facturatie — vastgelegde uitvoeringsfocus

## Doel
Maak in PR #4 de facturatie functioneel van contract tot controleerbare factuur, zonder de bestaande urenfacturatie te verstoren.

## Volgorde en acceptatiecriteria
1. **Factuuradministratie**: termijn- en goedgekeurd meerwerk omzetten in echte, uniek genummerde facturen in de bestaande `invoices`-tabel. Factuursnapshot bevat klant, regels, bedragen, btw, G-rekening, betalingstermijn en herkomst.
2. **Transactiezekerheid**: één database-transactie per uitgifte, unieke koppeling naar brontermijn/meerwerk, geen dubbele facturen, consistente rollback bij fouten. Herhaalde verzoeken mogen niet opnieuw factureren.
3. **Documenten**: factuur-PDF en archief/documentgeneratie voor deze factuurtypen; bestaande urenfacturen blijven ongewijzigd.
4. **Schermen**: contractmodus, termijnen, meerwerk, goedkeuring en facturen vanuit de bestaande FTD-interface kunnen beheren.
5. **Financiële keten**: nieuwe facturen zichtbaar in debiteurenoverzicht, betalingen en openstaande posten.
6. **Tests**: regressietests voor regie, aanneemsom, gecombineerd, termijnen, meerwerk, rechten, btw/G-rekening, afrondingen, dubbele uitgifte en foutafhandeling; uitvoeren en resultaten vastleggen.

## Randvoorwaarden
- Alleen branch `feature/billing-contracts-regie-fixed-term-morework`, PR #4.
- Niet mergen of naar VPS/productie uitrollen zonder geslaagde tests, geverifieerde SQLite-back-up en bevestigde deployrechten.
- Geen automatische voortgang claimen buiten actieve uitvoering.
- Geen nieuwe losse tussenplannen als vervanging van werkende functionaliteit.

## Actuele status
Contracten, termijnlogica, meerwerkgoedkeuring en reserverings-API zijn in ontwikkeling. Factuuruitgifte, documenten, UI en volledige tests nog niet bevestigd.
