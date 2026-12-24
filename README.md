# Rooster — Home Assistant add-on repository

Home Assistant add-on repository met **Rooster**: je MyManus-rooster, uren,
verlofsaldo en plus/min in de zijbalk, en je diensten in een
gedeelde iCloud-agenda en in een agenda van Home Assistant. In de map
[`iphone`](./iphone) staat een opdracht voor de app Opdrachten die op je iPhone
elke avond de wekker voor de volgende dag zet.

MyManus is de medewerkers-app van MANUS Workforce Management. Deze add-on leest
alleen. Er wordt niets teruggeschreven naar het rooster.

## Toevoegen aan Home Assistant

[![Open your Home Assistant instance and show the add add-on repository dialog with a specific repository URL pre-filled.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2FWaylikemark%2Frooster-app)

Of handmatig:

1. **Instellingen → Add-ons → Add-on Store**
2. Rechtsboven de drie puntjes → **Repositories**
3. Plak `https://github.com/Waylikemark/rooster-app` en klik **Toevoegen**
4. Installeer de add-on **Rooster** en start hem
5. Zet **Show in sidebar** aan. Het rooster open je via de zijbalk.

## Bedrijfsnaam instellen

Vul vóór het inloggen bij **Configuratie** je **Bedrijfsnaam** in. Dat is het
stuk na `ess.manus.plus/` in het adres waarop je inlogt. Neem het precies over,
ook als je bedrijf nu anders heet. Herstart daarna de add-on.

Deze repository is een aangepaste versie van
[stsanders06/rooster-app](https://github.com/stsanders06/rooster-app).

## Add-ons in deze repository

| Add-on | Beschrijving |
| --- | --- |
| [Rooster](./rooster_app) | Rooster, uren, verlofsaldo, plus/min en een iCloud- en Home Assistant-agenda vanuit MyManus |

Zie [de documentatie](./rooster_app/DOCS.md) voor installatie
en de agenda's.

## Zonder Home Assistant

Rooster draait ook als losse container, bijvoorbeeld op een Raspberry Pi, met een
eigen wachtwoord. Zie [DOCKER.md](./DOCKER.md).

## Ondersteunde architecturen

`aarch64` en `amd64` — dus onder andere Raspberry Pi 3/4/5 (64-bit), Home Assistant
Green, Yellow en x86-installaties. `armv7` wordt niet ondersteund: Home Assistant
heeft die architectuur per 2025.12 uitgefaseerd.

## Licentie

[MIT](./LICENSE)
