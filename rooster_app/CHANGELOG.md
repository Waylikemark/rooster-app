# Changelog

## 2.3.0

- **Zie met wie je werkt.** Tik op een dag: onder je dienst staan je collega's met hun functie en tijden, ook terug in de tijd. Na het bijwerken van de add-on verschijnen ze zodra de app je rooster heeft opgehaald.
- **Met foto.** Staat er in MyManus een foto van je collega, dan zie je die erbij. Tik erop om hem groter te zien.
- **Functies geef je zelf een naam.** MyManus stuurt alleen een code, en die verschilt per werkgever. Bij Instellingen → Functies vul je in wat elke code betekent.
- Standaard zien alleen beheerders van Home Assistant je collega's. Bij Instellingen → Andere gebruikers zet je ze ook voor anderen aan. Ze komen niet in je agenda's en niet in het exportbestand.

## 2.2.0

- **Rooster is niet meer alleen voor beheerders.** Bij Instellingen → Andere gebruikers kies je wat gebruikers zien die geen beheerder zijn: niets, alleen het rooster, alles bekijken of alles. Tot je iets kiest, zien zij niets.
- Staat Rooster na de update niet bij hen in de zijbalk? Zet bij de add-on "Weergeven in zijbalk" uit en weer aan.

## 2.1.1

- **De opdracht voor je iPhone werkt nu ook als hij vergrendeld is.** Past er geen wekkerregel bij je dienst, dan gebeurde er op een vergrendelde iPhone niets. Nu krijg je een melding dat je zelf een wekker moet zetten. Importeer de opdracht opnieuw om dit te krijgen; zie DOCS.md.

## 2.1.0

- **Inloggen bij MyManus doe je nu in de app.** De eerste keer vraagt de app om je bedrijfsnaam, gebruikersnaam en wachtwoord. Je ziet meteen of ze kloppen; herstarten hoeft niet meer. Wijzigen kan bij Instellingen → MyManus-gegevens.
- **Na deze update log je één keer opnieuw in.** De velden zijn uit de configuratie van de add-on verdwenen, en Home Assistant gooit de inhoud daarvan weg. Je rooster, instellingen en agenda's blijven staan.

## 2.0.4

- De tabbladen onderaan stonden soms te laag, tegen de streep onderin je iPhone aan.

## 2.0.3

- **Maand en Week.** Bij thema's met lichtere kaarten was de gekozen knop donkerder dan de balk eromheen. De gekozen knop is nu altijd de lichtste.

## 2.0.2

- **Een dienst sluit je door hem naar beneden te vegen.** Eerst ververste dat de pagina.

## 2.0.1

- **De tabbladen onderaan lopen door tot de rand van het scherm.** Er zat een lege strook onder. In een oudere Home Assistant blijft een smalle strook over.
- **Bij het verversen schijnen je diensten niet meer door de tabbladen heen.**

## 2.0.0

De app heeft een nieuw uiterlijk. Je instellingen, wekkerregels en agenda's blijven zoals ze zijn.

- **Past bij Home Assistant.** De app neemt je thema over: kleuren, licht of donker en lettertype. Op je telefoon staan de tabbladen onderaan, op een groot scherm staat je volgende dienst naast de kalender.
- **Rooster.** Bovenaan zie je hoe lang je nog moet werken of wanneer je weer moet. Tik op een dag voor alle details. De week is nu een tijdlijn. De dagweergave is weg.
- **Je wekker staat bij je dienst.** Past er geen regel, dan staat er "kies zelf".
- **Plus/min heeft een grafiek** met de stand per periode en wat MyManus verwacht.
- **Meldingen verschijnen onderin**, en je blijft op het scherm waar je was. Bij het bijwerken zie je hoe ver de app is. Gaat het mis, dan blijft de melding staan, met een knop om het opnieuw te proberen.
- **Instellingen** is een korte lijst met een eigen pagina per onderwerp.
- **Nederlands en Engels.** De app volgt de taal van Home Assistant. De tekst in je agenda's blijft Nederlands.
- **Je agenda's worden meteen bijgewerkt** na een wijziging in wekkers, uurcodes of afspraken. Na een nieuwe periode bij Ophalen of nieuwe inloggegevens haalt de app je rooster meteen op.
- Alle teksten zijn nagelopen en korter gemaakt.
- Het exportbestand heet nu `rooster-export.txt`.

## 1.19.0

- **De code is nu Engels.** Bestanden, functies, commentaar, tests en de namen in de database. Aan de schermen, je instellingen en je agenda's verandert niets.
- **Je bestaande gegevens gaan vanzelf mee.** Bij de eerste start zet de app de database om. Vooraf maakt hij een kopie: `/data/rooster-before-1.19.db`. Teruggaan naar een oudere versie kan alleen met die kopie of met een back-up van Home Assistant.
- De meldingen in het add-onlog zijn nu Engels.
- De links in de add-on wijzen naar deze repository in plaats van naar het origineel.
- Losse container: haal bij het bijwerken ook `docker-compose.yml` op, want de instelling `ZELFSTANDIG` heet nu `STANDALONE`. Je logt daarna één keer opnieuw in.

## 1.18.4

- **De opdracht voor de wekkers is nu onderdeel van de repository.** In de map `iphone` staat `Rooster_wekkers.shortcut`, voor de app Opdrachten op je iPhone. De opdracht zet elke avond om 20:00 de wekker voor de volgende dag, volgens de `Wekker:`-regel in de agenda. Bestaat er al een wekker met die tijd, dan zet hij die aan in plaats van een nieuwe te maken. Bij `Wekker: onbekend` vraagt hij welke tijd je wilt.
- DOCS.md beschrijft nu hoe je de opdracht importeert of zelf bouwt, met de namen uit iOS 27.3. Het oude stappenplan met een aparte opdracht "Wekker handmatig" is weg: de vraag zit in dezelfde opdracht.
- In de vraag van de opdracht staat nog een punt achter het vraagteken ("staan?."). Dat wordt in een latere versie met een nieuwe export hersteld.
- De app zelf is niet veranderd. Alleen de documentatie en het bestand zijn nieuw.

## 1.18.3

- **Wekkerregels: de tijdvelden openen de tijdkiezer van je telefoon.** Het cijferklavier had geen dubbele punt. Begintijd en wekker zijn nu tijdvelden, die op iOS en Android de eigen tijdkiezer openen. De server leest een tijd ook zonder dubbele punt: `0945` wordt `09:45`.

## 1.18.2

- **Wekkerregels: het filiaal kies je uit een lijst.** De typsuggesties uit 1.18.1 verschenen niet op de iPhone. Nu staat er een keuzelijst met de filialen uit je rooster, met naam en code, bijvoorbeeld `Sittard (3176)`. Staat je filiaal er niet bij, dan typ je het in het veld eronder. Een ingetypt filiaal gaat voor de lijst.

## 1.18.1

- **Wekkerregels: uurcodes kies je uit een lijst.** Een typfout in de uurcode kan zo niet meer. Een regel kan meerdere uurcodes tegelijk hebben: de wekker gaat dan bij elk van die codes, op dat filiaal en die begintijd.
- Het filiaal krijgt suggesties uit de filialen in je rooster.
- Regels uit 1.18.0 (met één uurcode) worden vanzelf overgenomen.

## 1.18.0

- **Wekkerregels.** Onder Instellingen staat nu een groep Wekkers. Een regel koppelt een filiaal, een uurcode en een begintijd aan een wekkertijd, bijvoorbeeld Sittard, 99, 09:45 → 08:10. De app zet in de notitie van de dienst in je iCloud-agenda `Wekker: 08:10`, of `Wekker: onbekend` als geen regel past. Alleen de eerste dienst van de dag krijgt die regel, een dag met verlof de hele dag geen. Zonder regels verandert er niets.
- De wekker zelf zet je iPhone, met een opdracht in de app Opdrachten. DOCS.md beschrijft de stappen.
- Nieuwe module `wekker.py` en nieuwe tests in `test_wekker.py`.

## 1.17.1

- **Opruiming na 1.17.0.** De oude bestanden `periode.py` en `templates/periode.html` (het weggehaalde tabblad Periode) zijn weg, evenals het ongebruikte euro-filter en een paar ongebruikte imports.
- Als de bedrijfsnaam (`tenant`) in de configuratie leeg is, zegt het vernieuwen dat nu duidelijk, in plaats van naar een ongeldig adres te gaan.
- Tests bijgewerkt: de bedrijfsnaam komt nu uit de testconfiguratie (sinds `manus.py` de naam uit de configuratie leest), en twee tests die nog op het oude maandscherm uitgingen kijken nu naar de weekweergave en de gegevens zelf. Nieuwe test voor de lege bedrijfsnaam.

## 1.17.0

- **De salarisberekening is weg**, en daarmee het tabblad Periode (dat in 1.16.0 de plaats van Maand innam). Alles wat de app over je uren en saldo laat zien, komt nu van MyManus: de uren per periode en het plus/min staan onder Plus/min, het verlof onder Verlof. De app rekent geen salaris, loonheffing, vakantiegeld, pensioen of overwerk meer uit.
- Weg uit Instellingen: de contractperioden (uurloon, vast maandloon, all-in, toeslagen, overwerk, pensioen, WGA), de cao-loonschaal en de bronnen. De groep Legacy bestaat niet meer; alleen het uitloggen in de losse versie staat nu onder Account.
- De oude tabel met contractgegevens en de geboortedatum en loonschaal worden bij het opstarten gewist.
- `/maand` en `/periode` sturen door naar het rooster.
- Het opruimen van de oude telling (urensaldo, verlofuren en overwerk uit het rooster) is hiermee af.

## 1.16.5

- Agenda-titels: het veld `{uren}` staat als uu:mm (7:30), niet meer als decimaal (7,5). Een titel die `{uren}` gebruikt, krijgt dus bij de volgende synchronisatie een andere tekst en de afspraken worden bijgewerkt.

## 1.16.4

- Overal uu:mm in plaats van decimalen, ook bij Plus/min, Verlof en de salariskaart (bijvoorbeeld 132:45 in plaats van 132,75). Alleen bedragen houden hun komma.

## 1.16.3

- Tabblad Periode: uren, plus/min, uren per week en compensatie staan als uu:mm, zoals in MyManus (128:38, +0:38), en niet meer als decimalen. De uu:mm komt rechtstreeks uit de minuten van MyManus, zodat er niets wegrondt. Plus/min en Verlof volgen in 1.16.4.

## 1.16.2

- Nieuw bij Instellingen, onder een contract met vast maandloon: **Uren boven het contract: naar het plus/min-saldo, niet erbij uitbetaald**. Aan: de regel "Extra uren" verdwijnt uit de salarisschatting, want het vaste maandloon verandert niet en de extra uren gaan als tijd naar je saldo. Uit (standaard, zoals het was): extra uren komen erbovenop. Bestaande installaties houden het gedrag dat ze hadden.

## 1.16.1

- Opgeruimd: de oude eigen urenteller (`urensaldo.py`) en de eigen telling van verlofuren, overwerk en gewerkte dagen uit het rooster zijn weg. Niets in de app gebruikte ze nog. Het rooster-tabblad gebruikt alleen nog de diensten zelf.

## 1.16.0

- **Het tabblad Maand is nu Periode.** Je bladert door de periodes van MyManus, met de naam van MyManus en de datums erbij (Periode 12-2026, 30 nov – 27 dec), op datum. Staat er een periode tussen met dezelfde naam als een van het jaar ervoor, dan wijzen de datums de goede aan.
- De kaart Uren toont de uren van de periode, het plus/min van de periode en de uren per week, volledig uit MyManus, ook voor de lopende en de volgende periode (met het label "verwacht" tot ze zijn afgesloten). Compensatie en toeslagen staan erbij zoals MyManus ze geeft.
- De salarisschatting rekent met de uren van MyManus. Het opgebouwde vakantiegeld staat nu onderaan, met wat er nog openstaat.
- Weg van dit tabblad: de verlofkaart (die staat onder Verlof), "Saldo dit jaar t/m …", "Los van deze telling" en de eigen telling van plus/min. Het plus/min staat onder Plus/min.
- `/maand` stuurt door naar `/periode`.

## 1.15.2

- Plus/min: onder "Afgesloten periodes" stonden periodes dubbel, met allemaal hetzelfde saldo. MyManus geeft de periodes van 2027 dezelfde namen als die van 2026 (Periode 01-2026 tot en met Periode 12-2026). Oudere versies hadden die komende periodes bewaard zonder te weten dat ze nog niet waren afgesloten, en de app telde ze als afgesloten. Een periode die nog niet is afgelopen wordt nu altijd als verwachting gezien, ook als hij uit een oudere versie komt: bij het opstarten, bij elke synchronisatie, en op het scherm zelf.

## 1.15.1

- **Nieuw tabblad Plus/min** (was Saldo), volledig uit MyManus. Bovenaan het saldo per het einde van de laatst afgesloten periode en wat MyManus verwacht aan het einde van de lopende periode, met de week tot waar het rooster loopt. Daaronder de lopende periode en de afgesloten periodes met begin, plus/min, eind en de uren per week. Gaat het saldo omlaag door een opname of uitbetaling, dan staat dat als "Opgenomen of uitbetaald"; MyManus geeft alleen het verschil.
- Het saldo loopt door over de jaren en begint niet meer op nul. Begint het saldo bij je werkgever wel in januari op nul, dan staat dat zo in MyManus en volgt de app dat.
- Nieuw onder Instellingen, Geavanceerd: **Saldi**. Kies welk saldo van MyManus het plus/min-saldo is (standaard automatisch) en zet andere saldi, zoals compensatie, erbij.
- De eigen jaarsom, de jaarprojectie en de tekst dat het saldo eind december wordt verrekend zijn weg. `/saldo` stuurt door naar `/plusmin`.
- Het tabblad Maand heeft zijn eigen plus/min nog; dat gaat in de volgende versie over op MyManus.

## 1.15.0

Eerste stap van het nieuwe plus/min-systeem: de gegevens kloppen en blijven actueel. Er verandert nog weinig op het scherm.

- De lopende en de volgende periode worden nu elke synchronisatie opnieuw opgehaald. Eerder werd een periode één keer bewaard en bleef de lopende periode (bijvoorbeeld december) op een oude tussenstand staan.
- De app onthoudt per periode of MyManus hem heeft afgesloten of dat het een verwachting uit het rooster is. Een verwachting wordt op de huidige schermen niet meer als definitief getoond.
- Een periode die inmiddels dicht is maar als verwachting was bewaard, wordt één keer opnieuw opgehaald, net als periodes uit een eerdere versie. Hooguit 20 periodes per sync; de eerste sync na de update kan daardoor wat langer duren.
- Per periode bewaart de app nu ook de uren per week en alle saldi die MyManus geeft (met de naam van MyManus), voor de nieuwe schermen.

## 1.14.6

- Verlof, opgenomen verlof: "begon eerder" en "loopt door" zijn weg. Een verlofregel die nog niet is goedgekeurd, krijgt de toevoeging "aangevraagd".
- Wijkt de som van de verlofregels in een periode af van wat MyManus voor die periode afschrijft (bijvoorbeeld bijzonder verlof, dat niet van je saldo afgaat), dan staat er onder de periode een korte regel met het verschil, in plaats van dat de cijfers zonder uitleg niet kloppen.

## 1.14.5

- Verlof, opgenomen verlof dit jaar is opgeruimd. Elke verlofregel staat op twee regels: de datums met rechts de uren, en eronder de soort verlof. De uren per dag staan ingeklapt achter "n dagen", als nette lijst met de datum links en de uren rechts.
- Een verlofregel die over twee periodes loopt, is nu verdeeld: elke periode toont alleen zijn eigen dagen en uren. Zo tellen de regels onder een periode op tot het totaal van die periode, en staat dezelfde 89 uur niet meer onder twee periodes.

## 1.14.4

- Verlof, opgenomen verlof dit jaar: bij elke verlofregel staan nu de uren, en bij een regel van meerdere dagen ook de uren per dag. MyManus zet geen uren bij een verlofregel, maar het rooster wel bij elke verlofdag: dat zijn de uren die je die dag had moeten werken, en die gaan van je verlof af. Gecontroleerd met echte gegevens: de dagen van 11 tot en met 13 november komen samen op 17,25 uur, precies wat MyManus voor die periode heeft afgeschreven, en 18 juni (bijzonder verlof) staat op 9,5 uur.
- De app haalt het rooster van een voorbije verlofweek één keer op en bewaart de uren. Een week die nog loopt, volgt zodra hij voorbij is. De eerste keer kan dat een paar keer synchroniseren duren (hooguit 25 weken per sync).
- Staat een verlofdag maar deels als verlof in het rooster, of is de week nog niet opgehaald, dan staat er geen getal in plaats van een gok.

## 1.14.3

- De export onder Geavanceerd haalt nu ook het rooster van een paar weken waarin je verlof had (per soort verlof de laatste twee, en de drie laatste verlofregels), met alleen het rooster zelf. Zo kan ik zien of MyManus de uren van een verlofdag in het rooster zet; daarmee kan de app later per verlofregel de opgenomen uren tonen. Vrije tekst bij een rooster-regel (`notes`) wordt weggehaald.

## 1.14.2

- Verlof, opgenomen verlof dit jaar: de verlofregels staan nu per periode van MyManus, met boven elke periode de uren die MyManus voor die periode heeft afgeschreven (samen het totaal opgenomen). MyManus geeft geen uren per verlofregel, dus die staan er niet. Een regel die over twee periodes loopt, staat bij allebei. Perioden die nog niet zijn afgesloten tellen niet mee.
- In de tabel Opbouw en opname staat een waarde die het hele verlofjaar hetzelfde is (zoals Meegenomen) één keer, met de toevoeging dat het voor het hele verlofjaar geldt.

## 1.14.1

- Verlof is overzichtelijker. Het saldo per de datum van MyManus en het verwachte saldo aan het einde van het verlofjaar staan nu onder elkaar, elk met een eigen kopje en in dezelfde vorm: het getal groot met de eenheid erachter, en de andere eenheid klein ernaast.
- Verlof na de datum van het saldo staat in een eigen kaart met die datum in de titel, direct onder het saldo.
- De tabel Opbouw en opname is korter: de eenheid staat eenmaal bovenaan en de dagen staan onder de uren. De uitsplitsing per soort verlof en de lijst met opgenomen verlof staan ingeklapt.

## 1.14.0

- **Verlof volledig uit MyManus.** De tab Verlof toont het saldo dat MyManus geeft, per de datum waarvoor het geldt, met het verwachte saldo aan het einde van het verlofjaar, de opbouw en opname, en elke rekening apart (bij een werkgever met wettelijk en bovenwettelijk verlof). Het verlofjaar en de eenheid (uren of dagen) volgt MyManus. Verlof na de datum van het saldo staat apart.
- De eigen verlofopbouw is weg: de opties `verlof_opbouw_uren` en `verlof_vanaf` zijn uit de add-onconfiguratie gehaald, en de berekening, het saldo op datum en de schatting van uren per verlofregel bestaan niet meer. Een waarde die je eerder instelde, telt niet meer mee.
- Levert MyManus geen verlofsaldo (404), dan verdwijnt het oude saldo en toont Verlof een uitleg.
- De kaart op Maand toont het saldo met de datum waarvoor het geldt.
- Verwijder uit je repo: `rooster_app/app/verlofopbouw.py` en `rooster_app/tests/test_verlofopbouw.py`.
- (Uit 1.13.4) De export onder Geavanceerd haalt nu ook het veld `employeeName` weg.

## 1.13.3

- Nieuw onder Instellingen → Geavanceerd: **MyManus-gegevens exporteren**. Eén tik geeft een tekstbestand met wat MyManus aanlevert: verlofsaldo, verlofboek en aanvragen, de afgesloten maanden van dit jaar, je profiel en het ruwe rooster van deze en vorige week, met alle velden die MyManus erbij zet. Je medewerkers- en filiaal-id, namen en vrije tekst worden er eerst uit gehaald; tokens en wachtwoorden zitten er nooit in. Alleen lezen: er wordt niets bij MyManus gewijzigd. Bedoeld om bij een vraag of fout mee te sturen.

## 1.13.2

- Het tabblad Maand toont de diensten niet meer; die staan op Rooster.

## 1.13.1

- De optie `sync_uren` (automatisch vernieuwen) is uit de add-onconfiguratie gehaald. Het interval stel je alleen nog in de app in, onder Instellingen → Synchroniseren. Standaard blijft 4 uur. Een waarde die je eerder in de add-onconfiguratie had gezet, telt niet meer mee; kijk dus na of het interval nog klopt.
- Teksten bij gebruikersnaam en wachtwoord in de add-onconfiguratie bijgewerkt: invullen in de app kan in de add-on niet meer.

## 1.13.0

- Nieuwe groep **Synchroniseren** in de instellingen. Het oude blok MyManus onder Legacy is daarin opgegaan en daar verdwenen. Je vindt er: de status (laatst gelukt, laatste poging, en de foutmelding als de laatste sync mislukte), de knop **Nu synchroniseren**, de instellingen voor automatisch ophalen, en **Agenda's opnieuw vullen** (verhuisd uit Geavanceerd).
- Het interval van het automatisch ophalen is nu ook in de app in te stellen. De waarde uit de add-onconfiguratie blijft de beginwaarde.
- Het venster dat wordt opgehaald is instelbaar: 0 tot 12 maanden terug en 1 tot 26 weken vooruit (standaard 2 maanden en 5 weken). Het geldt ook voor je iCloud- en Home Assistant-agenda. Diensten buiten het venster blijven bewaard.
- Bekijk je een maand die helemaal buiten het venster valt, dan zegt de app dat je alleen ziet wat eerder is opgehaald.
- Inloggen bij MyManus gebeurt in de add-on alleen nog in de add-onconfiguratie. De invulkaart in de app blijft in de losse versie, en in de add-on voor wie zijn gegevens daar al had opgeslagen. "Laatst gezien" (filiaal en functie) en je gebruikersnaam staan niet meer in de instellingen.
- Zonder inloggegevens verwijst de oproep op Rooster en Maand in de add-on naar de add-onconfiguratie.

## 1.12.3

- Instellingen: bij iCloud en bij de Home Assistant-agenda staat de laatste synchronisatie nu als "5 min geleden" in plaats van als een lange datum met tijdzone. Het bevestigingsscherm van de Home Assistant-agenda lijkt nu op dat van iCloud ontkoppelen.

## 1.12.2

- Tekstuele aanpassing bij het uitschakelen van de Home Assistant agenda.

## 1.12.1

- Home Assistant-agenda: het kiezen van een andere agenda is vervangen door **Naam wijzigen**. De app beheert één eigen agenda, dus er viel niets te kiezen en bij wisselen bleef de oude agenda achter. De naam wijzig je nu in Home Assistant zelf, de afspraken blijven staan. Je kunt de naam ook vóór de eerste vulling instellen; de agenda wordt dan met die naam gemaakt.
- Is de agenda in Home Assistant verwijderd, dan maakt de app bij de volgende synchronisatie een nieuwe.

## 1.12.0

- Nieuw: je diensten komen ook in een agenda van Home Assistant. Dezelfde regels als bij iCloud: alleen de uurcodes die aanstaan, dezelfde titel, dezelfde keuze voor verlof. Een herinnering hoort daar niet bij.
- De Home Assistant-agenda staat standaard aan. Kort na het starten na de update maakt de add-on een Lokale agenda met de naam Werk plus je bedrijfsnaam (bijvoorbeeld Werk Odido), of gebruikt een schrijfbare agenda die al zo heet. Je kiest later een andere agenda of een eigen naam onder Instellingen → Home Assistant-agenda.
- Uitzetten van de Home Assistant-agenda wist de afspraken die de app erin heeft gezet, na een bevestiging. De agenda zelf blijft in Home Assistant staan. Afspraken van jezelf blijven altijd staan.
- Instellingen opnieuw ingedeeld: Rooster, Agenda's, iCloud, Home Assistant-agenda, Geavanceerd, Legacy. Onder Agenda's staan de titel van een afspraak en de keuze voor verlof, en die gelden nu voor beide agenda's. Die twee instellingen zijn uit de iCloud-groep en uit de iCloud-instelstappen gehaald. De instelstappen van iCloud zijn daardoor drie in plaats van vijf. Je bestaande keuzes blijven staan.
- Uitloggen bij iCloud laat de titel en de verlofkeuze nu staan, omdat ze ook voor Home Assistant gelden.
- Onder Geavanceerd vult "Agenda's opnieuw vullen" nu alle agenda's die aanstaan.
- Nodig: de add-on vraagt bij deze update om extra toestemming (toegang tot de Home Assistant-API, `homeassistant_api: true`), en er komt een klein pakket bij (`websocket-client`). Zonder toestemming werkt de rest gewoon en zie je bij Instellingen een melding.
- Alleen in de add-on. In de losse versie zonder Home Assistant doet deze agenda niets.

## 1.11.3

- Rooster: in de lijst van de maandweergave zijn de tijden bij een ander filiaal ook groen, net als in de kalender, de week en de dag.

## 1.11.2

- Twee diensten op één dag met hetzelfde id uit MyManus worden allebei bewaard. Eerder bleef alleen de laatste over.
- Rooster, maandweergave: tik je op een voorbije dag met meer diensten, dan zie je ze allemaal in de lijst.
- In de notitie van een afspraak in je agenda staat nu ook de uurcode. Bestaande afspraken worden bijgewerkt.

## 1.11.1

- iCloud: de keuzerondjes tonen nu of ze aan staan.
- iCloud: het veld voor de naam van een nieuwe agenda verschijnt alleen bij Nieuwe agenda maken, en is leeg met een voorbeeld.
- Ontkoppelen zet de herinnering, de titel, de keuze voor verlof en de laatste synchronisatie terug naar de standaard.

## 1.11.0

- iCloud: zonder inloggen zie je alleen het inlogscherm. Na het inloggen loop je stap voor stap door de agenda (of een nieuwe agenda maken), herinnering, titel en verlof.
- Wisselen van agenda vult eerst de nieuwe en ruimt daarna de oude op. Ontkoppelen vraagt om bevestiging en wist de afspraken van deze app.
- Vullen en opruimen draaien op de achtergrond met een voortgangsbalk.
- De oude iCloud-instellingen onder Legacy zijn vervangen. Het vinkje om diensten naar de agenda te schrijven is weg, de knop Agenda opnieuw vullen staat onder Geavanceerd.

## 1.10.1

- Titel van afspraken: het voorbeeld staat onder het invoerveld en verandert terwijl je typt. De uitleg van de velden staat in de documentatie.

## 1.10.0

- Nieuw: de titel van een dienst in je iCloud-agenda is instelbaar, met velden zoals `{filiaal}` en `{uurcode}`. Bestaande afspraken worden bijgewerkt.

## 1.9.4

- Opruiming: de logica van het tabblad Rooster staat nu in `rooster_pagina.py` in plaats van in `main.py`. Niets werkt anders.

## 1.9.3

- Week en dag tonen het filiaal in kleur, verlof in oranje en een feestdag met een ★.
- De titel van een week is korter.

## 1.9.2

- Wissel in Rooster tussen de bestaande maandkalender en een week- of dagweergave.

## 1.9.0

- Feestdagen in de kalender op Rooster.
- Verlof gaat niet meer naar de iCloud-agenda, tenzij je dat aanzet onder Instellingen → Agenda.

## 1.8.9

- Uurcodes: een dienst met een gewone code (zoals 99) blijft altijd zichtbaar.
- Instellingen: de keuzevakjes passen weer op het scherm.

## 1.8.8

- Uurcodes uit MyManus worden bewaard. Diensten die MyManus niet als aanwezigheid ziet, zoals opname plus/min, zijn op Rooster standaard verborgen.
- Verborgen uurcodes gaan ook niet naar de iCloud-agenda.
- Instellingen heeft kopjes: Rooster, Geavanceerd en Legacy (de eerdere instellingen).

## 1.8.1

- Of de toeslag wordt uitbetaald of naar je saldo gaat, stel je nu per
  contractperiode in: **Toeslag omzetten in tijd**. Vóór 1 oktober 2026 werd
  hij uitbetaald; daar staat hij weer in het salaris en het bruto. Vanaf het
  vaste maandloon gaat hij naar je saldo. Een bestaande periode met vast
  maandloon krijgt het vinkje vanzelf.

## 1.8.0

- De toeslag staat niet meer in het salaris. Hij wordt omgezet in tijd en
  gaat naar je plus/min-saldo, net als in MyManus (Compensatie: overgezet,
  betalen 0:00). Hij telt dus niet meer mee in bruto, pensioen of netto.
- Bij de uren staat nu de toeslag zelf, in uu:mm zoals MyManus: bijvoorbeeld
  9:22 uur, met wat hij ongeveer waard is. Daaronder in het klein de uren
  met toeslag (18:45 à 50%).
- De uren met toeslag kwamen soms een honderdste te hoog uit (18,76 in plaats
  van 18,75). De minuten worden nu exact omgerekend en pas op het eind
  afgerond.

## 1.7.0

- Rooster draait nu ook los van Home Assistant, als container op een eigen
  Raspberry Pi (docker compose, standaard poort 8100). Zie DOCKER.md.
- Zonder de zijbalk vraagt de app zelf om een wachtwoord. De eerste keer
  kies je dat; na vijf foute pogingen moet je een kwartier wachten.
- De sessiecookie heeft een eigen naam, zodat de facturen-app op dezelfde Pi
  je niet uitlogt.
- In Home Assistant verandert er niets.

## 1.6.0

- Onder Verlof staat het verlofsaldo. Elke kalenderdag vanaf de startdatum
  bouwt een deel van de jaaruren op. Standaard is dat 144 uur per jaar
  vanaf 1 oktober 2026. Een gewoon jaar deelt door 365, een schrikkeljaar
  door 366, zodat een heel jaar precies op dat aantal uitkomt. Vóór de
  startdatum is er geen saldo.
- Het saldo van vandaag is wat er is opgebouwd min het goedgekeurde verlof
  tot vandaag. Een open aanvraag staat apart en gaat nog niet van dat
  getal af. Afgewezen aanvragen tellen niet mee.
- Bij Saldo op datum kies je een datum. Het verwachte saldo is de opbouw
  tot die datum, min goedgekeurd verlof tot dan, min open aanvragen tot
  dan. Een negatief saldo is rood en heet in de min.
- Staan er uren bij het verlof uit MyManus, dan gebruiken we die. Anders
  telt een hele dag de ingeroosterde uren, of zonder dienst een vijfde van
  de contracturen op maandag tot en met vrijdag.
- Het aantal uur per jaar en de startdatum stel je in bij de configuratie
  van de add-on.

## 1.5.0

- Bij een vast maandloon zie je het urensaldo. Dat is het verschil tussen
  de uren die meetellen en de contracturen, opgeteld per kalenderjaar.
  Verlof telt mee als gewerkt. Een nieuw jaar begint weer op nul.
- Op het maandscherm staat het saldo t/m die maand, en een indicatie van
  wat dat maal het uurloon ongeveer is. Uren die nog op het rooster staan,
  zijn als gepland gemarkeerd.
- Een contract dat halverwege de maand ingaat, telt die maand naar rato
  van de dagen.
- Onder Saldo staat het jaar: per maand de contracturen, de gewerkte uren,
  de plus/min en het lopende saldo, en een inschatting tot eind december.
- Stuurt MyManus een eigen saldo mee, dan staat dat erbij als
  "Volgens MyManus". Het wordt niet bij onze telling opgeteld. Het blijft
  in de gegevens van de add-on staan, ook als je later een ander jaar opent.

## 1.4.1

- Afspraken die je in de Agenda-app uit de gedeelde agenda haalt, komen bij
  de volgende keer vernieuwen terug. De app kijkt daarvoor naar de agenda
  zoals die nu is, niet naar een oude lijst. De balk noemt hoeveel
  afspraken er in het rooster horen, hoeveel er van deze app in de agenda
  stonden, en hoeveel er nieuw, bijgewerkt of weg zijn.
- Bij Instellingen staat **Agenda opnieuw vullen**. Die zet de diensten van
  deze app nog een keer in de gekozen agenda, ook als ze er al gelijk
  uitzagen. Afspraken van anderen blijven staan.
- Een week die MyManus nog niet heeft gepubliceerd, geeft geen melding meer.
  Week 46 van 2026 viel nog net in de vijf weken vooruit en was nog leeg;
  dat is geen storing. Een week die midden in het al opgehaalde rooster
  mislukt, noemt de balk de reden.

## 1.4.0

- Oude Scriptable-afspraken opruimen is weg. Die lijst klopte in de praktijk
  niet. Afspraken van het oude script haal je zelf uit de agenda. Afspraken
  van deze app in een vorige agenda kun je nog wel eerst bekijken en daarna
  weghalen.
- De agendalink is weg. Er is geen losse link meer om je rooster op te
  abonneren, en de add-on zet geen poort meer open. Je diensten komen in de
  gedeelde iCloud-agenda. De herinnering stel je daar in.
- De WGA-premie werknemer gaat van het netto af, ná de loonheffing. Het is
  het sv-loon maal het percentage, standaard 0,808%, afgerond op centen.
  Je past het percentage per contractperiode aan bij Instellingen. Een
  periode die nog op 0 stond krijgt eenmalig 0,808%.
- Afspraken die je zelf uit de gedeelde agenda haalt, komen bij de
  volgende keer ophalen terug. De app gaat af op de agenda zoals die nu
  is. Een oude verwijzing naar een weggehaalde afspraak wordt geen fout.
- Verlof dat maar een deel van de dag is, komt in de agenda met een tijd,
  bijvoorbeeld `Vrij vanaf 18:00`. Een hele dag blijft `Vrij`, zonder tijd
  en zonder herinnering. In de notitie staan je eigen tekst, de memo en de
  soort. Een openstaande aanvraag krijgt `(aangevraagd)` ervoor. Een
  afgewezen aanvraag komt niet in de agenda. Een dienst op dezelfde dag
  blijft een eigen afspraak.
- Een dienst telde sinds 1.3.0 soms twee keer mee. De sleutel veranderde,
  en het komende rooster gebruikte een ander id dan het weekrooster. De
  uren van zo'n maand lagen daardoor te hoog, en er verscheen overwerk dat
  er niet hoorde. Bij het starten gaan die dubbele rijen weg. In de
  gedeelde agenda verdwijnt alleen de extra afspraak van deze app.

## 1.3.0

- Diensten en verlof kunnen in een bestaande gedeelde iCloud-agenda gezet
  worden, na elke keer ophalen. Andere afspraken in die agenda blijven
  staan. Je kiest de agenda op naam, met een app-wachtwoord van Apple.
- Een dienst heet nu `17:00 - winkel`: de eindtijd en de winkelnaam. In de
  notitie staan winkelcode, afdeling (`03 - naam`), werktijd en pauze, en
  onderaan `[AUTO-ADDED]`. Twee uur van tevoren een herinnering; dat stel je
  in.
- Een verschoven diensttijd werkt de bestaande afspraak bij.
- iCloud ontkoppelen haalt het Apple-id en het app-wachtwoord weg. Die
  staan in de gegevensmap, en die map zit in een back-up van Home Assistant
  tot je ontkoppelt.
- Wissel je van agenda, dan kun je de afspraken van deze app in de vorige
  agenda eerst bekijken en daarna weghalen.

- Oudere afgesloten maanden worden ook opgehaald. Die bleven op
  gepland/geschat staan, met de uren van het rooster, omdat alleen de
  laatst afgesloten periode binnenkwam. Een maand die al definitief is,
  wordt niet elke keer opnieuw opgehaald.

## 1.2.0

- De standaardregels volgen de cao Doe-het-zelfbranche 2026-2027, het
  premieoverzicht van Pensioenfonds Detailhandel 2026 en de witte
  maandtabel van de Belastingdienst. Je kunt ze bij Instellingen nog
  aanpassen.
- Verlofopbouw bij all-in is 9,2308% per betaald uur. Vakantiegeld blijft
  8% en, als het wordt opgespaard, alleen een reservering op het scherm.
- Toeslag: 50% in de nacht tot 6:00, 50% maandag tot en met vrijdag vanaf
  21:00, 50% van zaterdag 18:00 tot en met zondag, en 100% op feestdagen.
  Een feestdag vervangt de 50%.
- Overwerk boven 9 uur op een dag of gemiddeld 40 uur per week staat aan.
  De eerste twee uur zijn 125%, daarna 150%. Uren tussen je contract en
  die grens blijven op het gewone uurloon. Zet het uit als je contract
  dat anders afspreekt.
- De loonheffing is de witte maandtabel van 2026, niet meer een
  jaarberekening gedeeld door twaalf. Opgespaard vakantiegeld noemt de
  tabel bijzondere beloningen, zonder dat bedrag van het netto af te halen.
- Bij Instellingen kun je een cao-loonschaal kiezen. Met een geboortedatum
  vult de app dan een leeg uurloon. Die datum blijft in de gegevens van de
  add-on. Een uurloon dat je zelf invult gaat voor.
- Onder Instellingen staan de bronnen van de bedragen.
- Op een smalle telefoon blijven de datumvelden in de kaart, met dezelfde
  hoogte als de andere velden. De afstanden tussen kop, veld, hulptekst,
  vinkje en knop zijn gelijk. Onder de balk van Home Assistant staat geen
  extra lege strook meer. Een leeg uurloon heeft een kort invoerveld; de
  uitleg staat eronder.
- In een tweekolomsrij staan de invoervelden op één lijn, ook als een
  label omslaat. Lange labels zijn korter, zoals Flexverlof (%).

## 1.1.0

- Een maand laat zien wat de uren van díe maand opleveren. Oktober toont
  alleen oktober, september alleen september. De geschatte loonheffing en
  het netto horen bij die maand.
- De melding over twee maanden in één uitbetaling is weg, net als de regels
  over in welke maand het loon op de rekening staat.
- Opgebouwd vakantiegeld blijft een reservering op het scherm. Het telt niet
  mee in het netto. Vakantiegeld dat elke maand wordt uitbetaald, zit wél in
  het loon van die maand.
- Bij de contractperioden kun je niet meer kiezen of het loon een maand
  later komt.

## 1.0.0

- Rooster uit MyManus, ongeveer twee maanden terug tot vijf weken vooruit,
  bewaard in de add-on zodat een oude maand blijft staan.
- Maandscherm met uren, toeslag, contract, geschat bruto en netto, en het
  verschil tussen de maand waarin je werkt en de maand waarin het loon komt.
- Twee meegeleverde contractperioden: hulpkracht t/m september 2026 (all-in,
  achteraf, uren × uurloon) en parttime vanaf oktober 2026 (vast maandloon
  van weekuren × 52/12, verlof telt mee als gewerkt, vakantiegeld loopt op
  tot mei). Oktober toont daardoor twee maanden in één uitbetaling. Het
  uurloon vul je zelf in.
- Vakantiegeld in mei wordt belast met de tabel bijzondere beloningen, niet
  met de maandtabel over het hele bedrag.
