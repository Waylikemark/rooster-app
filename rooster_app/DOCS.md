# Rooster

MyManus-rooster in de zijbalk van Home Assistant: gewerkte dagen, uren tegenover
je contract, een geschat bruto en netto, en je diensten in een gedeelde
iCloud-agenda en in een agenda van Home Assistant. Met een meegeleverde
opdracht voor de app Opdrachten zet je iPhone daar elke avond de wekker voor de
volgende dag uit.

De add-on leest alleen. Inloggen bij MyManus is de enige keer dat er iets
naar de server gaat; diensten wijzigen, verlof aanvragen of uren bevestigen
doet hij niet.

## Installatie

1. Ga naar **Instellingen → Add-ons → Add-on Store**.
2. Klik rechtsboven op de drie puntjes → **Repositories**.
3. Voeg toe: `https://github.com/Waylikemark/rooster-app`
4. De add-on **Rooster** verschijnt in de store. Klik erop en kies **Installeren**.
   De eerste keer duurt dit een paar minuten, omdat het image lokaal gebouwd wordt.
5. Vul onder **Configuratie** je bedrijfsnaam (`tenant`) in, en je MyManus-gebruikersnaam en wachtwoord in. Zet **Start on boot** aan als je dat wilt.
6. Klik **Starten** en zet **Show in sidebar** aan.
7. Open **Rooster** in de zijbalk, ga naar **Instellingen → Synchroniseren** en tik op **Nu synchroniseren**.

Het rooster open je alleen via de zijbalk. De add-on zet geen poort open.

## Configuratie

| Optie | Standaard | Betekenis |
| --- | --- | --- |
| `tenant` | leeg | Je bedrijfsnaam: het stuk na `ess.manus.plus/` in het adres waarop je inlogt. Verplicht. |
| `gebruikersnaam` | leeg | MyManus-gebruikersnaam. Vul hem hier in, en start de add-on opnieuw. |
| `wachtwoord` | leeg | MyManus-wachtwoord. Het veld is afgeschermd. |
| `log_level` | `info` | Hoeveel detail er in het add-onlog komt. |

Staan gebruikersnaam én wachtwoord in de add-on, dan gelden die. De
instellingenpagina kan ze dan niet overschrijven. Had je ze eerder in de app
ingevuld, dan staan ze nog in `/data/geheim.json` en blijft de invulkaart bij
Instellingen → Synchroniseren zichtbaar. Dat bestand is niet versleuteld en
staat vanaf het aanmaken op modus 0600. Een backup van Home Assistant neemt
`/data` mee, dus ook dit wachtwoord. Het afgeschermde veld in de
add-onconfiguratie is de nettere plek.

Het wachtwoord van MyManus blijft een gewoon wachtwoord. De sessie die de app
daarmee krijgt is dezelfde als in de browser en verloopt na een tot veertien
dagen. Bij een verlopen sessie logt de app zelf opnieuw in.

## Tabblad Rooster

Dit is het startscherm.

- Bovenaan staat je volgende dienst, daaronder een maandkalender.
- Blauw is je eigen filiaal, groen een ander filiaal, oranje is verlof.
  `verlof?` is nog niet goedgekeurd; een oranje streep is deels verlof.
- Een feestdag staat grijs in de kalender. Werk je die dag, dan zie je je dienst
  met een ★. MyManus geeft geen naam van de feestdag mee.
- Bij een dienst staat `Filiaal - Afdeling`. Zonder echte afdeling zie je
  alleen het filiaal.
- In de huidige maand zijn voorbije diensten verborgen. Tik op de dag in de
  kalender om er een te zien.
- Goedgekeurd verlof gaat van je dienst af. Dit geldt alleen op dit tabblad:
  Maand en de agenda's tonen de dienst nog wel.

Met de knoppen bovenaan wissel je tussen **Maand**, **Week** en **Dag**. De
maandweergave is hierboven beschreven. Week en dag tonen per dag je diensten
met filiaal, afdeling, pauze en uren, ook voorbije dagen. Een dienst in een
ander filiaal heeft groene tijden, verlof is oranje en een feestdag heeft een ★.
De pijltjes bladeren per week of per dag.

De uren per periode en je plus/min staan onder **Plus/min**.

## Uurcodes

Elke dienst heeft in MyManus een uurcode, bijvoorbeeld 99 (Gewerkt) of 77
(Teamoverleg). MyManus zegt er ook bij of de code als aanwezigheid geldt.
Diensten waarvan dat niet zo is, zoals opname plus/min, zijn standaard
verborgen op het tabblad Rooster. Onder **Instellingen → Geavanceerd** kies je
per code of je ze toch wilt zien. Staat de markering aan (**Instellingen →
Rooster**), dan krijgt zo'n dienst een rode streep en de naam van de code.
Een dienst zonder bekende code is altijd zichtbaar. Dezelfde keuze bepaalt wat
naar je agenda's gaat (iCloud en Home Assistant); verborgen diensten verdwijnen daar bij de volgende
synchronisatie. De tabbladen Plus/min en Verlof gebruiken de uren van MyManus zelf en hebben dit filter niet nodig.

## MyManus-gegevens exporteren

Onder **Instellingen → Geavanceerd** staat de knop **Bestand downloaden**. Hij
haalt het verlofsaldo, het verlofboek en de aanvragen (vorig, dit en volgend
jaar), alle afgesloten maanden van dit jaar, je profiel en het ruwe rooster van
deze en vorige week op en zet ze in één tekstbestand (`rooster-diagnose.txt`).
Je medewerkers- en filiaal-id, namen en vrije tekst worden eerst weggehaald;
tokens en wachtwoorden zitten er nooit in. Er wordt niets gewijzigd bij
MyManus. Het bestand is bedoeld om mee te sturen bij een vraag of fout.

## Wat er wordt opgehaald

Eens per paar uur (standaard 4, instelbaar onder Instellingen → Synchroniseren), en als je op **Nu synchroniseren** of op **Vernieuwen** tikt:

- het rooster van ongeveer twee maanden terug tot vijf weken vooruit. Dit venster stel je in onder **Instellingen → Synchroniseren**: tussen 0 en 12 maanden terug en tussen 1 en 26 weken vooruit. Een groter venster kost meer tijd bij het ophalen. Oudere diensten blijven bewaard, ook als ze buiten het venster vallen. Kijk je naar een maand die helemaal buiten het venster valt, dan zegt de app dat je alleen ziet wat eerder is opgehaald. Het venster geldt ook voor je agenda's.
  Een week die MyManus nog niet gepubliceerd heeft, telt als leeg en geeft
  geen melding. Lukt een week niet terwijl een latere week wél binnenkomt,
  dan staat de reden in de balk.
- afgesloten periodes van dit jaar en vorig jaar (uren, toeslag, plus/min).
  Een periode die al is opgeslagen blijft staan en wordt niet opnieuw
  opgehaald; de nieuwste wel, voor het geval die net is afgesloten.
- verlof en het verlofsaldo, inclusief aanvragen. Een afgewezen
  aanvraag komt niet mee. Een aanvraag die nog openstaat wel, met
  de aanduiding dat hij nog niet is goedgekeurd. Het tabblad Verlof
  rekent daar zelf een saldo uit; zie hieronder.

Staan de gedeelde iCloud-agenda en/of de Home Assistant-agenda aan, dan schrijft
de add-on daarna de diensten van datzelfde venster naar die agenda's. Verlof
gaat alleen mee als je dat aanzet onder **Instellingen → Agenda's**, voor beide
agenda's tegelijk.

De titel van een dienst in de agenda's stel je in onder **Instellingen →
Agenda's**. Hij geldt voor iCloud en voor Home Assistant. Je schrijft gewone tekst met velden tussen accolades,
bijvoorbeeld `Werken {filiaal}`. De beschikbare velden staan in de tabel hieronder.
Een leeg veld laat zijn scheidingsteken weg. Onder het invoerveld zie je meteen
hoe de titel van je volgende dienst wordt.

| Veld | Betekenis |
|---|---|
| `{begintijd}` | Begintijd van de dienst |
| `{eindtijd}` | Eindtijd van de dienst |
| `{filiaal}` | Filiaal |
| `{afdeling}` | Afdeling, leeg als er geen echte afdeling is |
| `{uurcode}` | Uurcode, bijvoorbeeld 99 |
| `{uurcodenaam}` | Naam van de uurcode, bijvoorbeeld Gewerkt |
| `{uren}` | Aantal uren, bijvoorbeeld 7:30 |
| `{pauze}` | Pauze in minuten |

 Standaard blijft de titel
`{eindtijd} - {filiaal}`. Na het opslaan worden de afspraken die al in de agenda
staan bijgewerkt; er komen geen nieuwe bij.

Oudere weken die MyManus niet meer teruggeeft, blijven in `/data` staan.
Een week die wél opnieuw binnenkomt, vervangt die hele week, ongeacht de
oude sleutel. Dezelfde dag met dezelfde begin- en eindtijd telt één keer,
ook als het weekrooster en de komende diensten een ander id gebruiken.
Een bestaande database wordt daar bij het starten op opgeschoond, zodat
een dienst die sinds 1.3.0 dubbel stond niet meer meetelt en de extra
afspraak uit de gedeelde agenda gaat. Afspraken van anderen blijven staan.

De winkel en het medewerkernummer komen uit MyManus na het inloggen. Die horen
niet in de configuratie.

## Verlof

Onder **Verlof** staat het saldo zoals MyManus het geeft. De app rekent
er niets bij en niets af.

- **Saldo** per de datum die MyManus noemt (meestal het einde van de laatst
  afgesloten periode), en het verwachte saldo aan het einde van het verlofjaar.
- **Opbouw en opname**: wat is meegenomen, opgebouwd, opgenomen, gecorrigeerd
  en vervalt, per die datum en aan het eind van het verlofjaar.
- **Rekeningen**: heeft MyManus meer dan één rekening (bijvoorbeeld wettelijk
  en bovenwettelijk), dan staat elke rekening apart, met de namen van MyManus.
- Het verlofjaar en de eenheid (uren of dagen) komen ook van MyManus.
- **Opgenomen verlof dit jaar**: per periode van MyManus, met de uren die MyManus
  afschreef. Bij elke verlofregel staan de uren, bij meerdere dagen ook per dag.
  MyManus geeft die uren niet bij het verlof zelf, maar het rooster zet bij een
  verlofdag de uren die je die dag had moeten werken. De app haalt het rooster
  van een voorbije verlofweek eenmalig op en bewaart de uren. Is een dag maar
  deels verlof, of is de week nog niet opgehaald, dan staat er geen getal.
- **Na de stand van MyManus**: verlof dat na de datum van het saldo valt. De
  uren komen erbij zodra de week voorbij is.

Levert je werkgever geen saldo, dan staat er een uitleg. Het saldo komt mee met elke
synchronisatie.

## Plus/min

Onder **Plus/min** staat je plus/min-saldo zoals MyManus het geeft. De app rekent
er niets bij en niets af.

- **Saldo** per het einde van de laatst afgesloten periode, en eronder wat
  MyManus verwacht aan het einde van de lopende periode, uit je rooster. Een
  verwachting verandert met je rooster en staat erbij met de week tot waar het
  rooster loopt.
- **Afgesloten periodes**, nieuwste eerst, met de namen en datums van MyManus.
  Tik op een periode voor het saldo aan het begin, de plus/min van die periode,
  het saldo aan het eind, de gerealiseerde uren en de uren per week.
- Gaat het saldo meer omlaag dan de plus/min van de periode verklaart, dan staat
  er **Opgenomen of uitbetaald**: MyManus geeft alleen dat verschil, niet welk
  van de twee het was. Gaat het omhoog, dan heet het **Correctie**.
- Het saldo loopt door over de jaren. Laat je werkgever het jaar op nul
  beginnen, dan staat dat in het saldo van MyManus en volgt de app dat vanzelf.
- **Welk saldo?** De app herkent het plus/min-saldo aan de naam. Herkent hij het
  verkeerde, of heet het bij je werkgever anders, dan kies je het onder
  Instellingen, Geavanceerd, Saldi. Daar zet je ook andere saldi van MyManus erbij,
  bijvoorbeeld compensatie. Het verlofsaldo staat altijd bij Verlof.
- Geeft MyManus geen plus/min-saldo, dan staat er een uitleg.

## Agenda van Home Assistant

Home Assistant heeft zelf agenda's. De add-on zet je diensten ook daarin, met
dezelfde regels als bij iCloud: dezelfde uurcodes, dezelfde titel, dezelfde
keuze voor verlof. Een herinnering hoort er niet bij; die stel je in Home
Assistant zelf in met een automatisering.

Deze agenda staat standaard aan. Kort na het starten van de add-on na de update
maakt hij een Lokale agenda (de agenda-integratie `local_calendar` van
Home Assistant) met de naam **Werk** plus je bedrijfsnaam, bijvoorbeeld
`Werk Odido`. Bestaat er al een schrijfbare agenda met die naam, dan gebruikt
hij die. Verwijder je de agenda in Home Assistant, dan maakt de app een nieuwe. Daarna vult hij de agenda met je diensten.

Onder **Instellingen → Home Assistant-agenda** kun je:

- **Naam wijzigen**: de agenda krijgt een andere naam in Home Assistant. De
  afspraken blijven staan. Je kunt de naam ook instellen voordat de agenda is
  gemaakt.
- **Uitzetten**: dit vraagt om bevestiging, want de afspraken die deze app in de
  agenda heeft gezet, worden gewist. De agenda zelf blijft in Home Assistant
  staan. Je kunt hem later weer aanzetten.

De add-on raakt alleen afspraken aan die hij zelf heeft gezet. Die herken je
aan een regel `[rooster-app:…]` onderaan de notitie. Haal je die regel weg,
dan ziet de add-on de afspraak niet meer als zijn eigen, en komt er een nieuwe.
Afspraken van jezelf in dezelfde agenda blijven staan.

**Toestemming.** Hiervoor staat `homeassistant_api: true` in de add-on. Home
Assistant vraagt daarom bij de update om extra toestemming. De add-on gebruikt
die toegang alleen om agenda's te lezen en afspraken in je gekozen agenda te
zetten, te wijzigen en te wissen. Hij doet dit via de Supervisor van Home
Assistant, niet via het internet. Zonder toestemming blijft de rest van de
add-on werken en zie je bij Instellingen een melding.

Deze agenda werkt alleen in de add-on, niet in de losse versie zonder Home
Assistant.

## Gedeelde iCloud-agenda

De add-on zet je diensten in een agenda die je al hebt, ook als je die met
je gezin deelt.

De add-on wijzigt alleen afspraken die hij zelf heeft gezet. Afspraken van
anderen blijven staan. Afspraken van een ouder script ook: die haal je zelf
weg in de agenda-app.

1. Ga op je iPhone of computer naar [account.apple.com](https://account.apple.com)
   en log in.
2. Open **Inloggen en beveiliging** en kies **App-specifieke wachtwoorden**.
   Maak een wachtwoord, bijvoorbeeld met de naam Rooster. Apple laat het
   één keer zien. Het gewone wachtwoord van je Apple-id werkt hier niet.
3. In de add-on, bij Instellingen → iCloud: vul het e-mailadres van je Apple-id
   en dat app-wachtwoord in en tik op **Inloggen**. Zolang je niet bent
   ingelogd, zie je alleen dit scherm. De add-on controleert meteen of het
   wachtwoord klopt en haalt al je agenda's op.
4. Loop de stappen door. Kies een agenda, of maak een nieuwe (voorgesteld
   wordt `Werk`). Stel daarna de herinnering in. Op de laatste stap controleer je alles
   en tik je op **Opslaan en synchroniseren**. Er is een voortgangsbalk; je
   kunt de pagina verlaten, het werk gaat door.
5. Daarna staan de diensten van ongeveer twee maanden terug tot
   vijf weken vooruit komen in die agenda. Haal je die afspraken daarna
   zelf weg, dan zet de volgende keer ophalen ze terug. De app kijkt daarvoor
   naar wat er nú in de agenda staat, niet naar een eerdere lijst. De balk
   zegt hoeveel afspraken er in het rooster horen, hoeveel er van deze app
   in de agenda stonden, en hoeveel er nieuw, bijgewerkt of weg zijn.
   Blijft de agenda leeg, tik dan bij Instellingen
   → Synchroniseren op **Agenda's opnieuw vullen**. Standaard heet een dienst
   bijvoorbeeld `17:00 - Bouwmarkt Voorbeeld`: de eindtijd en de winkelnaam;
   de titel stel je zelf in onder Instellingen → Agenda's. In de notitie
   staan de winkel met winkelcode, de afdeling als `07 - Verkoop`, de
   gewerkte tijd (`6u15m`), de pauze (`0u45m`) en de uurcode, bijvoorbeeld
   `Uurcode: 99 Gewerkt`. Onderaan staat
   `[AUTO-ADDED]`. Een hele vrije dag heet `Vrij` en heeft geen tijd en geen
   herinnering. Verlof dat om een kloktijd begint of eindigt, bijvoorbeeld
   vrij vanaf 18:00, is een afspraak met die tijd. In de notitie staan je
   eigen tekst, de memo en de soort, en onderaan `[AUTO-ADDED]`. Een dienst
   op dezelfde dag blijft een eigen afspraak. Een aanvraag die nog openstaat
   krijgt `(aangevraagd)` voor de titel. Een afgewezen aanvraag komt niet
   in de agenda.
6. Heb je nog een automatisering die dezelfde diensten in de agenda zet, zet
   die dan uit. Anders komen ze er dubbel in. Oude afspraken van dat script
   laat deze add-on staan.

Bij de herinnering stel je in hoeveel uur van tevoren die gaat. Standaard twee
uur. 0 zet hem uit.

Het app-wachtwoord staat in `/data/icloud.json` in de gegevensmap van de
add-on, niet in deze repository, en het bestand is alleen voor de add-on
leesbaar. Het komt niet in het log. Een back-up van Home Assistant neemt
`/data` mee, dus ook dit wachtwoord, tot je iCloud ontkoppelt.

Een dienst die uit het rooster verdwijnt, verdwijnt ook uit de agenda, maar
alleen binnen die periode en alleen als de afspraak van deze add-on is.
Buiten die periode laat de app bestaande afspraken staan. Schuift alleen
de tijd, dan wordt dezelfde afspraak bijgewerkt.

**Instellingen achteraf wijzigen.** De herinnering sla je op bij iCloud. De titel
en de verlofkeuze staan onder Instellingen → Agenda's en gelden voor alle
agenda's. De afspraken die al in je agenda's staan worden daarna
bijgewerkt; er komen geen nieuwe bij.

**Van agenda wisselen.** Kies bij Instellingen → iCloud een andere agenda. De
add-on vult eerst de nieuwe agenda en haalt daarna pas de afspraken van deze
app uit de oude. Lukt het opruimen niet, dan gebruik je al de nieuwe agenda en
kun je het opnieuw proberen of de oude afspraken laten staan.

**iCloud ontkoppelen.** Dit vraagt eerst om bevestiging, want alle afspraken die
deze app in de agenda heeft gezet, worden verwijderd, ook die van eerdere
maanden. Afspraken van anderen blijven staan. Daarna worden het Apple-id en het
app-wachtwoord verwijderd, en gaat de herinnering terug naar de standaard. De titel
en de keuze voor verlof blijven staan, want die gelden ook voor Home Assistant. De uurcodes blijven staan, want die gelden ook
voor het tabblad Rooster. Lukt het wissen niet, dan wordt er niets
ontkoppeld; je kunt het opnieuw proberen, of toch ontkoppelen zonder de
afspraken te wissen. Het kenmerk waarmee de app zijn eigen afspraken herkent,
blijft dan staan, zodat een volgende koppeling aan dezelfde agenda ze
overneemt en er geen tweede reeks ontstaat.

## Wekkers op je iPhone

De app zet geen wekker. Dat kan niet vanuit een add-on: alleen je iPhone mag een wekker zetten. De app doet het voorbereidende werk. Jij legt regels vast, de app zet het resultaat in de notitie van elke dienst in je iCloud-agenda, en de opdracht **Rooster wekkers** in de app Opdrachten (Shortcuts) zet er elke avond de wekker van. Je importeert die opdracht uit deze repository.

### Regels
Onder **Instellingen → Wekkers** staat een regel uit vier velden: filiaal, uurcodes, begintijd van de dienst en de wekkertijd. De uurcodes kies je uit een lijst: open **Uurcodes** en vink er een of meer aan. Een dienst krijgt een wekker als het filiaal, een van de aangevinkte uurcodes en de begintijd kloppen. Het filiaal kies je uit een lijst met de filialen uit je rooster (naam en code). Staat het er niet bij, typ dan de naam (`Sittard`) of de code (`3176`) in het veld eronder.

Voorbeeld: filiaal `Sittard`, uurcodes `99` en `77`, begintijd `09:45`, wekker `08:10`. Dezelfde uurcode mag in twee regels staan zolang de begintijd of het filiaal verschilt.

In de notitie van de afspraak komt dan een regel:
- `Wekker: 08:10` als er een regel past.
- `Wekker: onbekend` als geen regel past. Dat is het teken dat jij moet kiezen.

Alleen de eerste dienst van een dag krijgt zo'n regel, en een dag met verlof de hele dag geen. Zonder regels verandert er niets in je agenda. Na het opslaan zet je de regel met **Nu synchroniseren** meteen in de agenda.

### De opdracht op je iPhone
De opdracht **Rooster wekkers** doet het werk op je telefoon. Hij draait elke avond, kijkt in je agenda naar de diensten van de komende dag en zet de wekker. Je kunt hem importeren of zelf bouwen. Alle namen hieronder zijn die van de app Opdrachten in het Nederlands op iOS 27.3. Op een andere iOS-versie of taal kunnen ze iets anders heten.

**Importeren.** Het bestand staat in deze repository: [`iphone/Rooster_wekkers.shortcut`](../iphone/Rooster_wekkers.shortcut). Download het op je iPhone en open het in Opdrachten. Daarna:
1. De opdracht zoekt in de agenda **Werk**. Heet jouw agenda in de app Agenda anders, open dan de opdracht en kies bij de eerste actie, **Zoek Agenda-activiteiten**, je eigen agenda.
2. Kijk onder **Automatisering** of er een automatisering is die elke dag om 20:00 **Rooster wekkers** uitvoert. Ontbreekt die, maak hem dan: **Tijd van de dag**, **Direct uitvoeren**, en zet de melding bij het uitvoeren uit.
3. Opdrachten vraagt de eerste keer toestemming voor je agenda en je wekkers.

**Zelf bouwen.** Maak een opdracht met de naam **Rooster wekkers** met deze acties, in deze volgorde:

1. **Zoek Agenda-activiteiten** waarbij *Begindatum ligt in de volgende 1 dag* en *Agenda is* je rooster-agenda. Sorteer op **Begindatum**, **Oudste eerst**, zonder limiet.
2. **Herhaal met elk onderdeel in** het resultaat. Alles hieronder staat binnen de herhaling.
3. **Haal Notities op uit Herhaal onderdeel.**
4. **Identieke tekst** met het patroon `(?<=Wekker: )\d\d:\d\d` in de notities. Dat is de wekkertijd, bijvoorbeeld `08:10`.
5. **Als** dat resultaat **heeft een willekeurige waarde**:
   1. **Identieke tekst** `\d\d(?=:)` op de tijd (het uur) en daarna `(?<=:)\d\d` (de minuten).
   2. **Zoek Wekkers** waarbij *Uur is* het uur en *Minuten is* de minuten, met "alle van de volgende kenmerken waar zijn".
   3. **Als** dat resultaat een waarde heeft: **Zet Wekkers Aan**. Zorg dat er **Aan** staat en niet "Omschakelen".
   4. **Anders**: **Voeg wekker toe** met de gevonden tijd.
6. **Anders**, als de notitie `Wekker: onbekend` bevat (dus **Als** de notities **bevatten** `Wekker: onbekend`):
   1. **Identieke tekst** `(?<=Locatie: ).*` en `(?<=Uurcode: ).*` in de notities.
   2. **Vraag om invoer**, type **Tijd**, met als tekst: `Hoe laat moet de wekker staan? Begin ` + de **Begindatum** van het onderdeel in de notatie `HH:mm` + `. ` + de locatie + ` • uurcode ` + de uurcode. Annuleer je het venster, dan komt er geen wekker.
   3. Haal daaruit weer het uur en de minuten (`\d\d(?=:)` en `(?<=:)\d\d`), en daarna net als hierboven: **Zoek Wekkers** op uur en minuten, **Als** gevonden **Zet Wekkers Aan**, **Anders** **Voeg wekker toe** met de gekozen tijd.
7. Sluit alle **Als**-blokken en de herhaling af. Dat doet Opdrachten vanzelf.

Maak daarna een automatisering: **Tijd van de dag**, elke dag om bijvoorbeeld 20:00, die **Rooster wekkers** uitvoert. Kies **Direct uitvoeren**.

### Goed om te weten
- De opdracht maakt niet elke avond een nieuwe wekker. Hij zoekt eerst of er al een wekker is met dat uur en die minuten. Zo ja, dan zet hij die weer aan. Zo nee, dan maakt hij hem. Er staat dus één wekker per tijdstip dat je ooit nodig had, in plaats van een lijst die elke dag langer wordt.
- Een wekker zonder herhaling blijft na het afgaan uitgeschakeld in de lijst staan. De volgende keer dat die tijd nodig is, zet de opdracht hem weer aan.
- De opdracht herkent een bestaande wekker aan de tijd en aan het feit dat hij een naam heeft. Een eigen wekker op dezelfde tijd mét naam wordt dus ook aangezet. Een eigen wekker zonder naam wordt niet herkend: dan maakt de opdracht een extra wekker.
- Alleen de eerste dienst van een dag heeft een `Wekker:`-regel. Een dag met verlof, of een tweede afspraak op dezelfde dag, krijgt dus nooit een wekker en nooit een vraag.
- Staat er `Wekker: onbekend`, dan krijg je een vraag in plaats van een wekker. Daarin staan de begintijd, de locatie en de uurcode. Je kiest de tijd. Annuleren betekent geen wekker.
- De wekker staat op de tijd van de dag. Draait de opdracht om 20:00, dan gaat hij de volgende ochtend.
- De opdracht kijkt naar de komende dag vanaf het moment dat hij draait. Een dienst die morgen pas na 20:00 begint, valt buiten dat bereik.
- De agenda is pas bijgewerkt als de add-on heeft gesynchroniseerd. Staat het interval op 4 uur, dan is de agenda om 20:00 meestal vers genoeg. Staat het laatste rooster niet in je agenda, dan weet de opdracht het ook niet.
- Een dienst die later in het rooster wordt verplaatst, krijgt bij de volgende synchronisatie een nieuwe wekkerregel. De wekker van die dag staat dan alleen goed als de opdracht daarna nog draait.

## Eerste gebruik

1. Start de add-on en open hem via de zijbalk.
2. Controleer bij Instellingen → Synchroniseren of het inloggen er staat, en tik op **Nu synchroniseren**.
3. Zet bij Instellingen de gedeelde iCloud-agenda aan als de diensten in een
   agenda moeten die je al hebt. De agenda van Home Assistant staat al aan.

Na een update: stop de add-on en start hem opnieuw. Alleen opslaan is niet
genoeg, anders blijft de vorige versie draaien.
