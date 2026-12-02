# Bot Braterstwo – powiadomienia o nowych terminach

Co 15 minut loguje się na braterstwo.eu, sprawdza stronę **/szkolenia** (domyślnie: *Kolekcja* na *Waldorffa*) i wysyła powiadomienie na telefon, gdy:

- 🚨 pojawi się **nowy termin** (np. styczniowy),
- 👀 zmieni się wygląd kafelka istniejącego terminu (zwykle oznacza to, że **zwolniło się miejsce**).

Działa za darmo na GitHub Actions, więc komputer nie musi być włączony.

## Konfiguracja (ok. 10 minut)

### 1. Powiadomienia na telefonie (ntfy)
1. Zainstaluj aplikację **ntfy** (App Store / Google Play).
2. Dodaj subskrypcję (**+**) z unikalną, trudną do zgadnięcia nazwą, np. `filip-braterstwo-7k3q9`.
   Kanał jest publiczny dla każdego, kto zna nazwę, więc nie używaj prostej nazwy.

### 2. Repozytorium na GitHubie
1. Załóż konto na github.com (jeśli go nie masz) i utwórz **prywatne** repozytorium, np. `braterstwo-bot`.
2. Wgraj do niego zawartość tego folderu (**Add file → Upload files**). Folder `.github/workflows` też musi się znaleźć w repozytorium.
   Uwaga: w Finderze i Eksploratorze foldery z kropką bywają ukryte.
   Jeśli upload ich nie zabierze, utwórz plik ręcznie: **Add file → Create new file**, nazwa `.github/workflows/sprawdz.yml`, a jako treść wklej zawartość tego pliku.

### 3. Sekrety
W repozytorium wejdź w **Settings → Secrets and variables → Actions → New repository secret** i dodaj:

| Nazwa | Wartość |
|---|---|
| `BRATERSTWO_LOGIN` | e-mail lub login do Braterstwa |
| `BRATERSTWO_HASLO` | hasło |
| `NTFY_TOPIC` | nazwa kanału z kroku 1 |

Opcjonalnie w zakładce **Variables** możesz zmienić filtr:
- `FILTR_RODZAJ`, np. `Sport` (ustaw `*`, żeby obserwować wszystkie rodzaje),
- `FILTR_MIEJSCE`, np. `Brzozówka`.

### 4. Test
**Actions → Sprawdź terminy Braterstwa → Run workflow.**
Po chwili na telefon przyjdzie „Bot Braterstwo działa ✅” z liczbą widocznych terminów.
Od tej pory bot sprawdza stronę co 15 minut.

## Gdyby coś nie działało
- **„Logowanie nie zadziałało”**: sprawdź sekrety. Jeśli są dobre, strona może logować w nietypowy sposób, np. przez JavaScript albo captchę.
  Uruchom wtedy lokalnie `ZAPISZ_HTML=1 python bot.py` i podeślij plik `ostatnia_strona.html`.
- **„Widzę teraz 0 terminów”**: układ strony różni się od oczekiwanego. Wyślij zapisany HTML strony /szkolenia, a poprawię parser.
- Błąd zgłaszany jest **jeden raz**, a nie co 15 minut.
- GitHub może opóźnić start o kilka minut. Wyłącza też harmonogram po 60 dniach bez aktywności w repozytorium (wtedy wystarczy kliknąć **Enable workflow**).

## Uruchamianie lokalnie (zamiast GitHuba)
```bash
pip install -r requirements.txt
export BRATERSTWO_LOGIN=... BRATERSTWO_HASLO=... NTFY_TOPIC=...
python bot.py
```
Co 15 minut możesz go uruchamiać przez `cron` (Mac/Linux) albo Harmonogram zadań (Windows).
