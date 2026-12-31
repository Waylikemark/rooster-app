# Rooster: working notes

Home Assistant add-on: MyManus schedule, hours, leave and plus/minus balance.
Flask + SQLite + waitress. Calculation rules, API and pages are separate, because
the sync and the display of leave and balance must be testable without a web server.

- `rooster_app/app/dates.py`: day numbers and ISO weeks
- `rooster_app/app/time_balance.py` and `leave.py`: balance and leave from the figures of MyManus
- `rooster_app/app/ics.py`: calendar events as ICS
- `rooster_app/app/alarm.py`: alarm rules
- `rooster_app/app/manus.py`: read-only client
- `rooster_app/app/sync.py`: fetching and storing
- `rooster_app/app/storage.py`: SQLite in `/data`
- `rooster_app/app/migrations.py`: moves an installation from before 1.19.0 to the English names
- `rooster_app/app/schedule_page.py`: what the schedule page needs
- `rooster_app/app/icloud.py` and `ha_calendar.py`: writing to the calendars
- `rooster_app/app/icloud_admin.py` and `calendar_admin.py`: the settings of the calendars
- `rooster_app/app/access.py`: what users who are not an administrator may see
- `rooster_app/app/settings_pages.py`: the other settings
- `rooster_app/app/tasks.py`: one task in the background, with progress
- `rooster_app/app/sync_job.py`: a sync from start to finish, by button or on schedule
- `rooster_app/app/responses.py`: the answer to a form, as JSON or as a redirect
- `rooster_app/app/i18n.py`, `formats.py` and `locales/*.json`: all text on the screen
- `rooster_app/app/clock.py`: the current time; tests replace `clock.now`
- `rooster_app/app/main.py`: ingress, login, CSRF and the pages

There is no build step and no frontend framework: server-side Jinja, with
`static/app.css`, `static/app.js` and `static/theme.js`. The icons are Material
Design Icons, as paths in `icons.py`.

### How the screens work

- Forms are sent with `fetch`. After the answer `app.js` fetches the page again and
  replaces `<main>`, so the user stays where they were. Without JavaScript the same
  routes answer with a redirect. `data-plain` leaves a form to the browser.
- Anything slow runs in `tasks.py`. The message at the bottom asks `/task` how far
  it is, on every page.
- `theme.js` reads colors, dark mode, font and language from the Home Assistant page
  around the frame. The colors of branches, leave and errors stay ours.
- A text on the screen is a key in both `locales/nl.json` and `locales/en.json`.
  `test_i18n.py` finds missing and unused keys.

## Running and testing

There is no venv in the repository. Create one:

```bash
python3 -m venv .venv
.venv/bin/pip install -r rooster_app/app/requirements.txt \
                     -r rooster_app/tests/requirements.txt
```

Run the tests from the root (`pytest.ini` points to `rooster_app/tests`):

```bash
.venv/bin/python -m pytest
```

Start the app locally with its own data folder, so that you do not write to `/data`.
The sidebar check is only skipped by setting the ingress network to your own
machine and also sending the header. The header alone is not enough.

```bash
INGRESS_NETWORK=127.0.0.0/8 DATA_DIR=/tmp/rooster-demo PORT=8099 \
  .venv/bin/python rooster_app/app/main.py
```

Never put `INGRESS_NETWORK` in `config.yaml` or in a script that goes to Home
Assistant: only `172.30.32.2`, the address of the ingress proxy, may apply there.
Not the network `172.30.32.0/23`.

`config.yaml` and the constant `VERSION` in `main.py` must have the same version.

### Standalone container

`docker-compose.yml` + `rooster_app/Dockerfile.standalone` run the app without
Home Assistant, with `STANDALONE=1`. Ingress is completely off then, and the
gatekeeper asks for its own password (hash in `data/toegang.json`). The default
port is 8100. Updating: see DOCKER.md, chapter 3.

## Agreements

- **Code is English**: names, comments, log lines, tests and commit messages.
- **Colleagues are other people.** Keep only their name, photo, function and times, only on
  the screen of an administrator, or of others when the administrator turns that on. Not in calendars, the export or the log.
- **Text for the user is Dutch and English**, short and in plain language, in
  `locales/`. Notes in the calendars, DOCS.md, README.md and CHANGELOG.md are Dutch.
- **Comments explain why**, not what the code says.
- **Every change gets tests.**
- **No personal data in the repository.** No names, employee numbers, passwords,
  tokens or real schedules. Tests use made-up hours. Real data belongs in `/data`.
- **Read-only.** `ManusClient` refuses every POST except the token request, and
  every other method. The sync must not work around that.
- **No calculations of our own** on the figures of MyManus.

### Dutch names that must stay

These look like leftovers but are contracts with something outside the code:

- `geheim.json` (the MyManus login) and `toegang.json` in `/data`. A missing
  `geheim.json` signs the app out of MyManus; a missing `toegang.json` makes the
  standalone app ask for a new password.
- `dienst-…` and `verlof-…` in the UIDs. Another UID means a second event in the
  calendar of the user.
- `Wekker:`, `Locatie:` and `Uurcode:` in the note of an event, and the value
  `onbekend`. The shortcut in `iphone/` reads them.
- The fields in the title template, such as `{eindtijd}` and `{filiaal}`. The user
  types them.

### Pitfall in the tests

`conftest.py` cleans the database between tests through `TABLES`. When you add a
table, add it there too, otherwise data leaks from one test into the next.

### Pitfall with dates

MyManus day number 46303 is 10 October 2026. That is two days later than
`30 December 1899 + n`. The app counts from 1 January 1900. Do not "correct" this
to the Excel epoch: the whole schedule would move.

The ISO week year and the calendar year differ. 1 January 2021 belongs to week 53
of 2020. The API expects the week year.

## Releasing

On a push to `main` the CI builds the image; Home Assistant then offers the
update. The add-on has no `image` in `config.yaml` on purpose, so that the
Supervisor builds it locally. Describe in `CHANGELOG.md` what changes for the
user, in plain Dutch.
