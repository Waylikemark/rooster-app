# Rooster

MyManus-rooster in de zijbalk van Home Assistant: gewerkte dagen, uren tegenover
je contract, een geschat bruto en netto, en je diensten in een gedeelde
iCloud-agenda en in een agenda van Home Assistant.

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

Het vorige startscherm staat onder **Maand**.

## Uurcodes

Elke dienst heeft in MyManus een uurcode, bijvoorbeeld 99 (Gewerkt) of 77
(Teamoverleg). MyManus zegt er ook bij of de code als aanwezigheid geldt.
Diensten waarvan dat niet zo is, zoals opname plus/min, zijn standaard
verborgen op het tabblad Rooster. Onder **Instellingen → Geavanceerd** kies je
per code of je ze toch wilt zien. Staat de markering aan (**Instellingen →
Rooster**), dan krijgt zo'n dienst een rode streep en de naam van de code.
Een dienst zonder bekende code is altijd zichtbaar. Dezelfde keuze bepaalt wat
naar je agenda's gaat (iCloud en Home Assistant); verborgen diensten verdwijnen daar bij de volgende
synchronisatie. Het tabblad Maand en Saldo houden hier nog geen rekening mee.

## MyManus-gegevens exporteren

Onder **Instellingen → Geavanceerd** staat de knop **Bestand downloaden**. Hij
haalt het verlofsaldo, het verlofboek en de aanvragen (vorig, dit en volgend
jaar), alle afgesloten maanden van dit jaar, je profiel en het ruwe rooster van
deze en vorige week op en zet ze in één tekstbestand (`rooster-diagnose.txt`).
Je medewerkers- en filiaal-id, namen en vrije tekst worden eerst weggehaald;
tokens en wachtwoorden zitten er nooit in. Er wordt niets gewijzigd bij
MyManus. Het bestand is bedoeld om mee te sturen bij een vraag of fout.

## Wat er wordt opgehaald

Eens per paar uur (standaard 4, instelbaar onder Instellingen → Synchroniseren), en als je op **Nu synchroniseren** of op het tabblad Maand op **Vernieuwen** tikt:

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
| `{uren}` | Aantal uren, bijvoorbeeld 7,5 |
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

Levert je werkgever geen saldo, dan staat er een uitleg en blijft de kaart op
Maand leeg. Het saldo komt mee met elke synchronisatie.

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

## Het maandscherm

Elke maand is **gepland/geschat** zolang er nog geen afgesloten periode voor is,
en **definitief** zodra die er is. Bij een definitieve maand komen de uren en de
toeslag uit MyManus. Bij een geplande maand telt de app ze uit het rooster,
volgens de cao Doe-het-zelfbranche (artikel 8.2.1): 50% maandag tot en met
zaterdag van 0:00 tot 6:00, 50% maandag tot en met vrijdag van 21:00 tot
24:00, 50% van zaterdag 18:00 tot en met zondag, en 100% op een feestdag.
De feestdag vervangt de 50%. Feestdagen worden uitgerekend, inclusief
Pasen. Koningsdag schuift naar 26 april als 27 april een zondag is.
Bevrijdingsdag telt alleen in een lustrumjaar. Die regels staan bij
Instellingen.

Het contract per maand is de weekuren × 52/12. Dertig uur per week is daarmee
130 uur, niet dertig keer het aantal dagen gedeeld door zeven. Verlofdagen
(maandag tot en met vrijdag) tellen mee als gewerkte uren in die plus/min:
een vijfde van de weekuren per vrije dag. Verlof dat maar een deel van
de dag is, telt daar niet als hele vrije dag. Als MyManus een eigen plus/min
meestuurt, staat dat er los bij. Dat is hun cijfer voor die maand, niet
automatisch hetzelfde als jouw contracturen.

Bij vast maandloon loopt het verschil tussen die uren en de contracturen
op als urensaldo. Alleen de maanden van zo'n periode tellen mee, en een
maand die halverwege ingaat naar rato van de dagen. Verlof telt mee.
Een afgesloten maand gebruikt de gerealiseerde uren uit MyManus; de
lopende maand en wat er nog op het rooster staat, is gepland. Het saldo
geldt per kalenderjaar en begint in januari weer op nul. Op het maandscherm
staat het tot en met die maand, met een indicatie: het saldo maal het
uurloon. Het saldo van MyManus staat onder Plus/min. Heeft MyManus zelf een saldo (plus/min van de maand, of een
begin- en eindsaldo), dan staat dat ernaast als "Volgens MyManus". Het
wordt niet bij onze telling opgeteld. De opgehaalde maanden blijven in de
gegevensmap staan, dus een eerder jaar blijft zichtbaar.

Bruto en netto zijn een schatting. De loonheffing op gewoon loon is de
witte maandtabel van de Belastingdienst, mét loonheffingskorting, in
stappen van € 4,50. Voor een jaar waarvoor de app nog geen tabel heeft,
gebruikt hij de laatste die hij kent en zegt het scherm "tabellen van" dat
jaar. Het netto heet een schatting omdat het uurloon, de uren en de
premies een benadering van de strook zijn. De heffing zelf is de tabel.

### Wat een maand laat zien

Het scherm toont het loon van de uren die je in die maand hebt gewerkt.
Oktober laat alleen de oktoberuren zien, september alleen die van september.
De loonheffing is de witte maandtabel over dat maandloon, alsof die maand
op zichzelf staat. Twee maanden worden niet bij elkaar opgeteld.

De meegeleverde perioden, die je zelf aanpast:

- **Hulpkracht**, t/m 30 september 2026. Flex, vergeleken met 12 uur per week
  (het contract is 3 tot 12; zet het aantal dat jij wilt aanhouden). All-in:
  het uurloon plus 9,2308% verlofuren plus 8% vakantiegeld daarover. Dat
  vakantiegeld zit in het bruto en het netto van die maand. 9,2308% is
  24 dagen, 182,4 uur op een fulltimejaar van 1976 uur.
- **Parttime verkoopmedewerker**, vanaf 1 oktober 2026. 30 uur per week, vast
  maandloon (130 uur × uurloon). Verlof wordt gewoon doorbetaald; uren boven
  het contract komen er los bij en minuren blijven een saldo. 8% vakantiegeld
  bouwt op. Dat staat als reservering op het scherm en telt niet mee in het
  netto. Je ziet wat er nog openstaat tot de mei waarin het vrijkomt.

Het uurloon staat bewust leeg. Vul het in bij de hulpkracht; de parttime
periode neemt dat over tot je daar een eigen bedrag neerzet. Of zet bij
Instellingen een cao-loonschaal en een geboortedatum. De schaal stelt dan
het uurloon voor zolang het veld leeg is, en een leeftijdsstap gaat in in
de maand van de verjaardag. De geboortedatum blijft in de gegevensmap.

### Hoe de bedragen zijn opgebouwd

Voor een all-in maand, in de volgorde van de strook:

- salaris = uren × uurloon, of bij vast maandloon de contracturen × uurloon
  plus de uren erboven
- overwerk, als dat aan staat: boven 9 uur op een dag, of boven gemiddeld
  40 uur per week over 4 aaneengesloten weken. De eerste twee van die uren
  zijn 125% van het uurloon, de rest 150%. Het uur zelf zit al in het
  salaris, dus alleen de 25% of 50% komt erbij. Uren tussen het contract en
  die grens blijven op het gewone tarief. Een afgesloten maand heeft dit
  niet apart, omdat MyManus daar één toeslaggetal levert
- uitbetaald verlof = uren × flexpercentage × uurloon, alleen bij all-in
- vakantiegeld = 8% over salaris plus dat verlof, niet over de toeslag en
  niet over het overwerk. Uitbetaald vakantiegeld zit in de maand.
  Opgebouwd vakantiegeld is een reservering. De tabel bijzondere
  beloningen schat de loonheffing bij uitbetaling, op het jaarloon van die
  maand maal twaalf, en rondt af in het voordeel van de werknemer. Dat
  bedrag gaat niet van het netto af
- pensioen = werknemersdeel 6,1875% over het brutoloon ná de eigen premie.
  De grondslag is het sv-loon min de franchise, en minimaal nul. De
  franchise van € 18.680 per jaar gaat naar rato van de uren tegenover een
  fulltime maand van 38 × 52/12 uur. Fulltime is dat € 1.556,67 per maand.
  Het pensioengevend loon stopt bij € 79.409 per jaar
- loonheffing over het sv-loon van deze gewerkte maand, volgens de witte
  maandtabel. Opgebouwd vakantiegeld hoort daar niet bij. Op de strook
  heet dat loon het loon voor de loonheffing
- WGA-premie = sv-loon × het percentage, afgerond op centen. Dat is
  dezelfde grondslag als de loonheffing. Standaard 0,808%. De werkgever
  verhaalt de premie voor het WGA-hiaat op de werknemer, dus het bedrag
  gaat ná de loonheffing van het netto af. Het percentage stel je per
  contractperiode in, bij Instellingen onder **WGA-premie werknemer (%)**,
  zodat een ander jaar een ander tarief kan hebben. Bij 0% blijft de regel
  van het scherm af. Een periode die nog op de oude standaard 0 stond,
  krijgt eenmalig 0,808%

Bij een definitieve maand komt de toeslag uit `compensationGained`: dat zijn
de toeslagminuten zelf. 300 minuten bij 50% is 5 uur toeslag, oftewel
10 bijzondere uren. De app rekent minuten / 60 en rondt pas op het eind af,
zodat 562,5 minuten 9:22 uur toeslag is over 18:45 uur, niet 18,76.

Met het vinkje **Toeslag omzetten in tijd** bij een contractperiode komt de
toeslag niet in het salaris; zonder vinkje wordt hij uitbetaald en telt hij
mee in het bruto. MyManus zet hem bij omzetten als tijd over naar het
plus/min-saldo (Compensatie: opgebouwd, overgezet, betalen 0:00). Op het
maandscherm staat hij daarom bij de uren, in uu:mm zoals MyManus, met
ernaast wat hij ongeveer waard is (toeslaguren × uurloon × percentage). Dat
bedrag telt niet mee in het bruto, het pensioen of het netto.

## Bronnen

De standaardbedragen komen uit openbare stukken. Je kunt ze in Instellingen
aanpassen.

- [Cao Doe-het-zelfbranche, 1 juli 2026 tot en met 30 juni 2027](https://www.fnv.nl/getmedia/5ab70fbb-60c4-4009-b7a8-b45529f19094/1040-doe-het-zelfbranche-cao-01-07-2026-tm-30-06-2027-v11082026.pdf)
- [Pensioenfonds Detailhandel, premieoverzicht 2026](https://pensioenfondsdetailhandel.nl/content/Publicaties/Rekenvoorbeelden/Premieoverzicht-2026.pdf)
- [Belastingdienst, witte maandtabel 2026](https://download.belastingdienst.nl/belastingdienst/dl/rekenhulpen/loonheffing/2026/v01/pdf/wit_mnd_nl_std_20260101.pdf)
- [Belastingdienst, tabel bijzondere beloningen 2026](https://download.belastingdienst.nl/belastingdienst/dl/rekenhulpen/loonheffing/2026/v01/pdf/wit_bb_nl_std_20260101.pdf)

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

## Eerste gebruik

1. Start de add-on en open hem via de zijbalk.
2. Controleer bij Instellingen → Synchroniseren of het inloggen er staat, en tik op **Nu synchroniseren**.
3. Vul het uurloon van de hulpkracht in. De periode erna neemt het over tot je
   het vervangt.
4. Loop de twee contractperioden na: uren per week, all-in, vakantiegeld,
   pensioenpercentage en franchise, en de toeslagregels.
5. Zet bij Instellingen de gedeelde iCloud-agenda aan als de diensten in een
   agenda moeten die je al hebt. De agenda van Home Assistant staat al aan.

Na een update: stop de add-on en start hem opnieuw. Alleen opslaan is niet
genoeg, anders blijft de vorige versie draaien.
