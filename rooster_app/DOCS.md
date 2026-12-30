# Rooster

Je MyManus-rooster in de zijbalk van Home Assistant: je diensten, je plus/min en
je verlof. De add-on zet je diensten ook in een agenda van iCloud en van Home
Assistant. Met een meegeleverde opdracht zet je iPhone daar elke avond de wekker
van.

De add-on leest alleen. Hij wijzigt geen diensten, vraagt geen verlof aan en
bevestigt geen uren. Alle uren en saldi komen van MyManus; de app rekent er
niets bij of af.

## Installatie

1. Ga naar **Instellingen → Add-ons → Add-on Store**.
2. Kies rechtsboven bij de drie puntjes **Repositories** en voeg
   `https://github.com/Waylikemark/rooster-app` toe.
3. Open de add-on **Rooster** en kies **Installeren**. Home Assistant bouwt hem
   zelf; dat duurt de eerste keer een paar minuten.
4. Start de add-on en zet **Weergeven in zijbalk** aan.
5. Open **Rooster** in de zijbalk en log in met je gegevens van MyManus. De
   bedrijfsnaam is het stuk na `ess.manus.plus/` in het adres waarop je inlogt.

De app controleert je gegevens meteen en haalt daarna je rooster op.

De app is alleen bereikbaar via de zijbalk. Er staat geen poort open.

Je gegevens wijzig je bij **Instellingen → MyManus-gegevens**. Je wachtwoord
staat onversleuteld in `/data/geheim.json`, alleen leesbaar voor de add-on. Het
zit ook in back-ups van Home Assistant.

Bij **Configuratie** staat alleen nog `log_level`: hoeveel er in het logboek
komt. Standaard is dat `info`.

## Andere gebruikers

Rooster staat bij iedereen in de zijbalk. Beheerders van Home Assistant zien
alles. Wat andere gebruikers zien, kiest een beheerder bij **Instellingen →
Andere gebruikers**:

| Keuze | Wat zij kunnen |
| --- | --- |
| Niets | Zij zien alleen een melding. Dit is de standaard. |
| Alleen het rooster | Je diensten en verlofdagen bekijken |
| Alles bekijken | Ook Plus/min en Verlof bekijken |
| Alles | Ook bijwerken, instellingen wijzigen en je gegevens exporteren |

Collega's zien zij pas als je **Collega's tonen** aanzet, met foto, functie en
tijden.

De keuze geldt voor alle andere gebruikers samen. Om te weten wie beheerder is,
vraagt de add-on de gebruikerslijst op bij Home Assistant. Hij bewaart die niet.

Staat Rooster na de update nog niet bij een andere gebruiker in de zijbalk, zet
dan bij de add-on **Weergeven in zijbalk** uit en weer aan.

## Uiterlijk en taal

De app neemt het thema van Home Assistant over: de kleuren, licht of donker en
het lettertype. De kleuren van je diensten staan vast, omdat ze iets betekenen.

De app is in het Nederlands en het Engels. Hij volgt de taal die je in Home
Assistant hebt gekozen; bij elke andere taal dan Nederlands zie je Engels. De
tekst in je agenda's blijft altijd Nederlands, want de opdracht op je iPhone
leest die.

## Rooster

Bovenaan staat de dienst van nu of je volgende dienst. Daaronder kies je
**Maand** of **Week**, met de pijltjes blader je. Tik op een dag voor de
details: uren, filiaal, wekker, pauze en uurcode.

| In de kalender | Betekenis |
| --- | --- |
| Blauw | Je eigen filiaal |
| Groen | Een ander filiaal |
| Oranje | Verlof. Gestreept is aangevraagd, een lijn bovenaan is deels verlof. |
| Rode lijn onderaan | Een andere uurcode dan gewerkt |
| Grijs | Feestdag. Een ster betekent dat je die dag werkt. |

Goedgekeurd verlof gaat op dit scherm van je dienst af. In je agenda's blijft de
dienst staan zoals MyManus hem geeft.

Onder de kalender staan je komende diensten, met je wekker als je
[wekkerregels](#wekkers-op-je-iphone) hebt. **Kies zelf** betekent dat er geen
regel past.

### Collega's

Tik op een dag om te zien wie er tegelijk met jou werkt, met functie en tijden.
Dat werkt voor alle weken die de app ophaalt, als MyManus bij jouw werkgever de
pagina Collega's heeft. Oudere weken blijven bewaard, net als je diensten.

Tik op een foto om hem groter te zien. Een nieuwe foto in MyManus komt bij de
volgende synchronisatie vanzelf mee, ook bij eerdere diensten.

Van de functie stuurt MyManus alleen een code. Wat die betekent, verschilt per
werkgever en vul je in bij Instellingen → Functies. Zonder naam zie je de code.

De app bewaart naam, foto, functie en tijden, ook in back-ups van Home Assistant. Een
collega die volgens MyManus niet aanwezig is, staat er niet bij. Standaard
zien alleen beheerders ze; bij [Andere gebruikers](#andere-gebruikers) zet je ze
ook voor anderen aan. Ze komen niet in je agenda's en niet in
het exportbestand.

## Plus/min

Je saldo op het einde van de laatst afgesloten periode, met het verloop in een
grafiek. Tik op een punt voor de stand van toen. De gestippelde lijn gaat naar
wat MyManus verwacht aan het einde van de lopende periode. Die verwachting
verandert mee met je rooster.

Tik op een periode voor het begin- en eindsaldo en de uren per week. Zakt je
saldo meer dan de plus/min van die periode verklaart, dan staat er **Opgenomen of
uitbetaald**. MyManus geeft alleen het verschil, niet welk van de twee het was.

De app herkent het saldo aan de naam. Klopt dat bij jouw werkgever niet, kies het
dan bij **Instellingen → Saldi**. Daar kun je ook andere saldi laten zien.

## Verlof

Je saldo op de datum die MyManus noemt, en wat je naar verwachting overhebt aan
het einde van het verlofjaar.

- **Nog niet verwerkt**: verlof na die datum. Het zit nog niet in het saldo.
- **Opbouw en opname**: hoe het saldo is opgebouwd.
- **Opgenomen dit verlofjaar**: per periode, met de uren die MyManus afschreef.
- **Per soort verlof**: bijvoorbeeld wettelijk en bovenwettelijk.

De uren per verlofdag haalt de app uit je rooster: op een verlofdag staan daar de
uren die je had moeten werken. Is een week nog niet voorbij, of was je een dag
maar deels vrij, dan staat er geen getal.

## Bijwerken

De app haalt je rooster elke 4 uur op, van 2 maanden terug tot 5 weken vooruit.
Dat pas je aan bij **Instellingen → Ophalen**. Meteen bijwerken doe je met de
verversknop. Onderin zie je hoe ver hij is; je kunt gewoon verder in de app.

- Diensten van buiten die periode blijven bewaard, maar wijzigingen zie je daar
  niet meer.
- Een week die MyManus nog niet heeft gepubliceerd, geeft geen melding.
- Lukt het niet, dan blijft de melding staan tot je hem sluit of op **Opnieuw**
  tikt. Je ziet dan het rooster van de vorige keer.

## Uurcodes

Elke dienst heeft een uurcode, bijvoorbeeld 99 (Gewerkt). Diensten die MyManus
niet als aanwezig telt, zoals opname van plus/min, zijn standaard verborgen. Bij
**Instellingen → Uurcodes** kies je per code of je hem wilt zien, in de app en in
je agenda's.

## Afspraken in je agenda's

Bij **Instellingen → Afspraken** stel je in hoe een dienst heet en of je verlof
ook in je agenda's komt. Dat geldt voor iCloud en voor Home Assistant.

De titel is gewone tekst met velden, bijvoorbeeld `Werken {filiaal}`. Je ziet
meteen hoe je volgende dienst gaat heten. Standaard is het
`{eindtijd} - {filiaal}`.

| Veld | Betekenis |
|---|---|
| `{begintijd}` en `{eindtijd}` | De tijden van de dienst |
| `{filiaal}` | Het filiaal |
| `{afdeling}` | De afdeling, leeg als MyManus er geen geeft |
| `{uurcode}` en `{uurcodenaam}` | Bijvoorbeeld 99 en Gewerkt |
| `{uren}` | Bijvoorbeeld 7:30 |
| `{pauze}` | De pauze in minuten |

De app wijzigt en verwijdert alleen afspraken die hij zelf heeft gemaakt.
Verandert je rooster, dan verandert de afspraak mee. Haal je er zelf een weg, dan
staat hij er de volgende keer weer. Mist er iets, tik dan op **Afspraken opnieuw
zetten**.

### iCloud

1. Maak op [account.apple.com](https://account.apple.com), bij **Inloggen en
   beveiliging**, een app-wachtwoord. Je gewone wachtwoord werkt hier niet.
2. Vul bij **Instellingen → iCloud** je e-mailadres en dat app-wachtwoord in.
3. Kies een agenda of maak een nieuwe. Een gedeelde agenda kan ook.

Je kiest hier ook hoe lang voor je dienst je een melding krijgt. Standaard is dat
2 uur.

**Andere agenda.** Tik op de naam van de agenda. De app vult eerst de nieuwe en
haalt daarna zijn afspraken uit de oude.

**Loskoppelen.** De app haalt al zijn afspraken uit de agenda en wist je
Apple-gegevens. Lukt het opruimen niet, dan blijft iCloud gekoppeld. Je kunt het
dan opnieuw proberen of de afspraken laten staan.

Het app-wachtwoord staat in `/data/icloud.json`, alleen leesbaar voor de add-on.
Het zit ook in een back-up van Home Assistant, tot je iCloud loskoppelt.

### Home Assistant

Deze agenda staat standaard aan. De app maakt een lokale agenda met de naam
**Werk** plus je bedrijfsnaam, of gebruikt een agenda die al zo heet. Bij
**Instellingen → Home Assistant** verander je de naam of zet je hem uit. Een
melding maak je in Home Assistant zelf, met een automatisering.

De app herkent zijn afspraken aan de regel `[rooster-app:…]` onderaan de notitie.
Laat die staan, anders komt er een tweede afspraak bij.

Hiervoor heeft de add-on toegang tot Home Assistant nodig
(`homeassistant_api: true`). Hij gebruikt die voor agenda's en om te zien wie
beheerder is.

## Wekkers op je iPhone

Alleen je iPhone kan een wekker zetten. Jij legt in de app vast welke wekker bij
welke dienst hoort. De app schrijft dat in je iCloud-agenda, en de opdracht
**Rooster wekkers** zet er elke avond de wekker van.

### Regels

Bij **Instellingen → Wekkers** maak je regels met een filiaal, een begintijd, een
of meer uurcodes en de tijd van de wekker. Bijvoorbeeld: Sittard, begin 09:45,
uurcode 99, wekker 08:10. In de notitie van de afspraak komt dan:

- `Wekker: 08:10` als er een regel past;
- `Wekker: onbekend` als er geen regel past. Je iPhone vraagt dan hoe laat, of
  stuurt een melding als hij vergrendeld is.

Alleen de eerste dienst van een dag krijgt een wekker, en een dag met verlof
geen. Zonder regels verandert er niets in je agenda. Na het opslaan werkt de app
je agenda meteen bij.

### De opdracht op je iPhone
De opdracht **Rooster wekkers** doet het werk op je telefoon. Hij draait elke avond, kijkt in je agenda naar de diensten van de komende dag en zet de wekker. Je kunt hem importeren of zelf bouwen. Alle namen hieronder zijn die van de app Opdrachten in het Nederlands op iOS 27.3. Op een andere iOS-versie of taal kunnen ze iets anders heten.

**Importeren.** Het bestand staat in deze repository: [`iphone/Rooster_wekkers.shortcut`](../iphone/Rooster_wekkers.shortcut). Download het op je iPhone en open het in Opdrachten. Daarna:
1. De opdracht zoekt in de agenda **Werk**. Heet jouw agenda in de app Agenda anders, open dan de opdracht en kies bij de eerste actie, **Zoek Agenda-activiteiten**, je eigen agenda.
2. Kijk onder **Automatisering** of er een automatisering is die elke dag om 20:00 **Rooster wekkers** uitvoert. Ontbreekt die, maak hem dan: **Tijd van de dag**, **Direct uitvoeren**, en zet de melding bij het uitvoeren uit.
3. Open de opdracht, tik op ⓘ en dan op **Privacy**, en sta toe dat hij draait als je iPhone vergrendeld is. Anders zet hij dan geen wekkers.
4. Opdrachten vraagt de eerste keer toestemming voor je agenda en je wekkers. Laat de opdracht daarom één keer zelf lopen.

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
   2. **Als** de variabele **Apparaatdetails**, met de keuze **Is vergrendeld**, **niet waar** is. De volgende twee stappen staan daarbinnen.
   3. **Vraag om invoer**, type **Tijd**, met als tekst: `Hoe laat moet de wekker staan? Begin ` + de **Begindatum** van het onderdeel in de notatie `HH:mm` + `. ` + de locatie + ` • uurcode ` + de uurcode. Annuleer je het venster, dan komt er geen wekker.
   4. Haal daaruit weer het uur en de minuten (`\d\d(?=:)` en `(?<=:)\d\d`), en daarna net als hierboven: **Zoek Wekkers** op uur en minuten, **Als** gevonden **Zet Wekkers Aan**, **Anders** **Voeg wekker toe** met de gekozen tijd.
   5. **Anders** (je iPhone is vergrendeld): **Toon melding** met de locatie, de begintijd en de uurcode.
7. Sluit alle **Als**-blokken en de herhaling af. Dat doet Opdrachten vanzelf.

Maak daarna een automatisering: **Tijd van de dag**, elke dag om bijvoorbeeld 20:00, die **Rooster wekkers** uitvoert. Kies **Direct uitvoeren**. Sta bij ⓘ → **Privacy** toe dat de opdracht draait als je iPhone vergrendeld is.

### Goed om te weten
- De opdracht maakt niet elke avond een nieuwe wekker. Hij zoekt eerst of er al een wekker is met dat uur en die minuten. Zo ja, dan zet hij die weer aan. Zo nee, dan maakt hij hem. Er staat dus één wekker per tijdstip dat je ooit nodig had, in plaats van een lijst die elke dag langer wordt.
- Een wekker zonder herhaling blijft na het afgaan uitgeschakeld in de lijst staan. De volgende keer dat die tijd nodig is, zet de opdracht hem weer aan.
- De opdracht herkent een bestaande wekker aan de tijd en aan het feit dat hij een naam heeft. Een eigen wekker op dezelfde tijd mét naam wordt dus ook aangezet. Een eigen wekker zonder naam wordt niet herkend: dan maakt de opdracht een extra wekker.
- Alleen de eerste dienst van een dag heeft een `Wekker:`-regel. Een dag met verlof, of een tweede afspraak op dezelfde dag, krijgt dus nooit een wekker en nooit een vraag.
- Staat er `Wekker: onbekend`, dan krijg je een vraag in plaats van een wekker. Daarin staan de begintijd, de locatie en de uurcode. Je kiest de tijd. Annuleren betekent geen wekker.
- Is je iPhone op dat moment vergrendeld, dan kan hij de vraag niet laten zien. Je krijgt dan een melding, en er staat **nog geen wekker**. Zet hem zelf in Klok, of ontgrendel je iPhone en voer **Rooster wekkers** nog een keer uit: dan krijg je de vraag alsnog.
- De wekker staat op de tijd van de dag. Draait de opdracht om 20:00, dan gaat hij de volgende ochtend.
- De opdracht kijkt naar de komende dag vanaf het moment dat hij draait. Een dienst die morgen pas na 20:00 begint, valt buiten dat bereik.
- De agenda verandert pas als de add-on je rooster heeft opgehaald. Gebeurt dat elke 4 uur, dan is de agenda om 20:00 meestal vers genoeg. Staat het laatste rooster niet in je agenda, dan weet de opdracht het ook niet.
- Een dienst die later in het rooster wordt verplaatst, krijgt bij de volgende keer bijwerken een nieuwe wekkerregel. De wekker van die dag staat dan alleen goed als de opdracht daarna nog draait.

## Gegevens exporteren

Bij **Instellingen → Gegevens exporteren** maak je een tekstbestand
(`rooster-export.txt`) met wat MyManus geeft: je saldi, verlof, periodes, profiel
en het rooster van deze en vorige week. Je nummers, namen en vrije tekst zijn
eruit gehaald. Wachtwoorden zitten er nooit in. Handig om mee te sturen als er
iets niet klopt.
