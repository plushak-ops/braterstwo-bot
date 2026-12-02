#!/usr/bin/env python3
"""
Bot Braterstwo – powiadamia o nowych terminach szkoleń na braterstwo.eu/szkolenia.

Działanie (jedno uruchomienie = jedno sprawdzenie):
  1. loguje się na braterstwo.eu Twoim kontem,
  2. czyta kafelki szkoleń (np. "Kolekcja / 02 gru (śr): 266zł / 08:30 - 15:00 / Waldorffa"),
  3. porównuje z poprzednim stanem (plik stan.json),
  4. gdy pojawi się nowy termin albo kafelek zmieni status na "available"
     (zwolni się miejsce) – wysyła powiadomienie na telefon przez ntfy.sh.

Konfiguracja przez zmienne środowiskowe:
  BRATERSTWO_LOGIN   – e-mail / login do braterstwa (wymagane)
  BRATERSTWO_HASLO   – hasło (wymagane)
  NTFY_TOPIC         – nazwa Twojego kanału w aplikacji ntfy (wymagane)
  FILTR_RODZAJ       – rodzaj szkolenia, domyślnie "Kolekcja" (puste = wszystkie)
  FILTR_MIEJSCE      – miejsce, domyślnie "Waldorffa" (puste = wszystkie)
  NTFY_SERVER        – domyślnie https://ntfy.sh
  STAN_PLIK          – domyślnie stan.json obok skryptu
"""

import json
import os
import re
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE = "https://braterstwo.eu"
URL_LOGIN = f"{BASE}/zaloguj"
URL_SZKOLENIA = f"{BASE}/szkolenia"
ZNACZNIK_NIEZALOGOWANY = "Zaloguj się, by odkryć"

LOGIN = os.environ.get("BRATERSTWO_LOGIN", "")
HASLO = os.environ.get("BRATERSTWO_HASLO", "")
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "")
NTFY_SERVER = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
FILTR_RODZAJ = os.environ.get("FILTR_RODZAJ", "Kolekcja").strip().strip("*")
FILTR_MIEJSCE = os.environ.get("FILTR_MIEJSCE", "Waldorffa").strip().strip("*")
STAN_PLIK = Path(os.environ.get("STAN_PLIK", Path(__file__).with_name("stan.json")))

# "02 gru (śr): 266zł"
RE_DATA = re.compile(
    r"(\d{1,2})\s+(sty|lut|mar|kwi|maj|cze|lip|sie|wrz|paź|paz|lis|gru)\w*\s*\(([^)]*)\)\s*:?\s*([\d\s]+)\s*zł",
    re.IGNORECASE,
)
RE_GODZINY = re.compile(r"\d{1,2}:\d{2}\s*-\s*\d{1,2}:\d{2}")


# ---------------------------------------------------------------- powiadomienia
def powiadom(tytul: str, tresc: str, priorytet: str = "high", tagi: str = "dart") -> None:
    # repozytorium jest publiczne – w logach nie pokazujemy szczegółów terminów
    print(f"[ntfy] wysłano: {tytul}")
    if not NTFY_TOPIC:
        return
    try:
        requests.post(
            f"{NTFY_SERVER}/{NTFY_TOPIC}",
            data=tresc.encode("utf-8"),
            headers={
                "Title": tytul.encode("utf-8"),
                "Priority": priorytet,
                "Tags": tagi,
                "Click": URL_SZKOLENIA,
            },
            timeout=20,
        )
    except requests.RequestException as e:
        print(f"Nie udało się wysłać powiadomienia ({type(e).__name__})", file=sys.stderr)


# ---------------------------------------------------------------- logowanie
def zaloguj(s: requests.Session) -> None:
    """Uniwersalne logowanie: znajduje formularz z polem hasła i go wypełnia."""
    r = s.get(URL_LOGIN, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")

    form = None
    for f in soup.find_all("form"):
        if f.find("input", {"type": "password"}):
            form = f
            break
    if form is None:
        raise RuntimeError("Nie znalazłem formularza logowania na /zaloguj")

    dane = {}
    pole_login = None
    for inp in form.find_all(["input", "select", "textarea"]):
        nazwa = inp.get("name")
        if not nazwa:
            continue
        typ = (inp.get("type") or "text").lower()
        if typ == "password":
            dane[nazwa] = HASLO
        elif typ in ("text", "email") and pole_login is None:
            pole_login = nazwa
            dane[nazwa] = LOGIN
        elif typ in ("checkbox", "radio"):
            if inp.has_attr("checked") or "pamiętaj" in nazwa.lower() or "remember" in nazwa.lower():
                dane[nazwa] = inp.get("value", "on")
        elif typ in ("submit", "button", "image"):
            if inp.get("value") is not None:
                dane.setdefault(nazwa, inp.get("value"))
        else:
            dane[nazwa] = inp.get("value", "")
    if pole_login is None:
        raise RuntimeError("Nie znalazłem pola loginu/e-maila w formularzu")

    akcja = urljoin(r.url, form.get("action") or r.url)
    metoda = (form.get("method") or "post").lower()
    if metoda == "get":
        s.get(akcja, params=dane, timeout=30).raise_for_status()
    else:
        s.post(akcja, data=dane, timeout=30, headers={"Referer": r.url}).raise_for_status()


# ---------------------------------------------------------------- parsowanie
STATUSY = {
    "available": "WOLNE",
    "reg-active": "Twoja rezerwacja",
    "full": "pełne",
    "unavailable": "niedostępne",
}


def _status(klasy) -> str:
    for k in ("reg-active", "available", "unavailable", "full"):
        if k in klasy:
            return k
    return "inne"


def _txt(el) -> str:
    return " ".join(el.get_text(" ", strip=True).split()) if el else ""


MIESIACE = {"sty": 1, "lut": 2, "mar": 3, "kwi": 4, "maj": 5, "cze": 6, "lip": 7,
            "sie": 8, "wrz": 9, "paź": 10, "paz": 10, "lis": 11, "gru": 12}


def _dzien(dz: int, mies: str) -> str:
    """'27', 'sty' -> '2027-01-27' (rok zgadujemy: miesiąc wyraźnie wcześniejszy = przyszły rok)."""
    dzis = date.today()
    m = MIESIACE.get(mies.lower(), 1)
    rok = dzis.year + (1 if m < dzis.month - 1 else 0)
    try:
        return date(rok, m, dz).isoformat()
    except ValueError:
        return f"{rok}-{m:02d}-{dz:02d}"


def _czy_wolne(status: str, wolne_txt: str | None) -> bool:
    """Wolne miejsce: kafelek 'available' albo (przy Twojej aktywnej rezerwacji)
    szary kafelek z liczbą miejsc w nawiasie, np. 'Żmigrod (1)'."""
    if status == "available":
        return True
    if status in ("reg-active", "full"):
        return False
    return bool(wolne_txt) and wolne_txt.strip() not in ("0", "")


def parsuj(html: str) -> dict:
    """Czyta kafelki .event-tile ze strony /szkolenia."""
    soup = BeautifulSoup(html, "html.parser")
    terminy = {}
    for tile in soup.select(".event-tile"):
        rodzaj = _txt(tile.select_one(".tile-header"))
        data_txt = _txt(tile.select_one(".tile-date"))
        godziny = _txt(tile.select_one(".tile-time"))
        miejsca_txt = _txt(tile.select_one(".tile-spaces"))
        m = RE_DATA.search(data_txt)
        if not m:
            continue
        # "PH Arms (>2)" -> miejsce "PH Arms", wolne "(>2)"
        wolne = re.search(r"\(([^)]*)\)\s*$", miejsca_txt)
        miejsce = re.sub(r"\s*\([^)]*\)\s*$", "", miejsca_txt)
        sekcja = tile.find_parent(class_="city-section")
        strzelnica = _txt(sekcja.select_one(".city-header")) if sekcja else ""

        if FILTR_RODZAJ and FILTR_RODZAJ.lower() not in rodzaj.lower():
            continue
        if FILTR_MIEJSCE and FILTR_MIEJSCE.lower() not in f"{miejsce} {strzelnica}".lower():
            continue

        data = f"{int(m.group(1)):02d} {m.group(2).lower()} ({m.group(3)})"
        cena = re.sub(r"\s", "", m.group(4)) + "zł"
        status = _status(tile.get("class", []))
        klucz = f"{rodzaj}|{data}|{godziny}|{miejsce}"
        opis = f"{rodzaj} – {data}, {godziny}, {miejsce}, {cena}"
        if wolne:
            opis += f", miejsc: {wolne.group(1)}"
        terminy[klucz] = {
            "opis": opis,
            "status": status,
            "wolne": _czy_wolne(status, wolne.group(1) if wolne else None),
            "dzien": _dzien(int(m.group(1)), m.group(2)),
            "rodzaj": rodzaj,
        }
    return terminy


# ---------------------------------------------------------------- stan
def wczytaj_stan() -> dict:
    if STAN_PLIK.exists():
        return json.loads(STAN_PLIK.read_text(encoding="utf-8"))
    return {}


def zapisz_stan(stan: dict) -> None:
    STAN_PLIK.write_text(json.dumps(stan, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")


BLEDY_DO_ALARMU = int(os.environ.get("BLEDY_DO_ALARMU", "3"))


def zglos_blad(stan: dict, komunikat: str) -> None:
    """Powiadamia o błędzie dopiero po kilku nieudanych próbach z rzędu i tylko raz,
    żeby chwilowe problemy z siecią (np. wybudzanie laptopa) nie spamowały."""
    print("BŁĄD – szczegóły w powiadomieniu na telefonie", file=sys.stderr)
    stan["bledy_z_rzedu"] = stan.get("bledy_z_rzedu", 0) + 1
    if stan["bledy_z_rzedu"] >= BLEDY_DO_ALARMU and stan.get("ostatni_blad") != komunikat:
        powiadom("Bot Braterstwo – problem", komunikat, priorytet="default", tagi="warning")
        stan["ostatni_blad"] = komunikat
    zapisz_stan(stan)


# ---------------------------------------------------------------- główna logika
def nowa_sesja() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    )
    return s


def main(s: requests.Session | None = None) -> int:
    """Jedno sprawdzenie. Podana sesja jest używana ponownie (logowanie tylko gdy trzeba)."""
    stan = wczytaj_stan()
    if not (LOGIN and HASLO):
        print("Ustaw BRATERSTWO_LOGIN i BRATERSTWO_HASLO", file=sys.stderr)
        return 2

    try:
        if s is None:
            s = nowa_sesja()
            zaloguj(s)
            r = s.get(URL_SZKOLENIA, timeout=30)
        else:
            r = s.get(URL_SZKOLENIA, timeout=30)
            if ZNACZNIK_NIEZALOGOWANY in r.text:
                zaloguj(s)
                r = s.get(URL_SZKOLENIA, timeout=30)
        r.raise_for_status()
    except Exception as e:  # noqa: BLE001
        zglos_blad(stan, f"Nie udało się pobrać strony ({type(e).__name__}).")
        return 1

    if ZNACZNIK_NIEZALOGOWANY in r.text:
        zglos_blad(stan, "Logowanie nie zadziałało – sprawdź login i hasło.")
        return 1

    if os.environ.get("ZAPISZ_HTML"):
        Path("ostatnia_strona.html").write_text(r.text, encoding="utf-8")

    teraz = parsuj(r.text)
    poprzednie = stan.get("terminy")
    pierwsze_uruchomienie = poprzednie is None
    poprzednie = poprzednie or {}

    def etykieta(v):
        if v.get("wolne") and v["status"] != "available":
            return f"{v['opis']} [WOLNE – najpierw zwolnij swoją rezerwację]"
        if v.get("wolne"):
            return f"{v['opis']} [WOLNE]"
        return f"{v['opis']} [{STATUSY.get(v['status'], v['status'])}]"

    # Twoje aktywne rezerwacje: rodzaj -> najwcześniejsza data
    rezerwacje = {}
    for v in teraz.values():
        if v["status"] == "reg-active":
            r = v["rodzaj"]
            rezerwacje[r] = min(rezerwacje.get(r, v["dzien"]), v["dzien"])

    def interesujacy(v):
        """Gdy masz już rezerwację na ten rodzaj szkolenia – tylko terminy wcześniejsze od niej."""
        rez = rezerwacje.get(v["rodzaj"])
        return rez is None or v["dzien"] < rez

    nowe = [
        etykieta(v) for k, v in teraz.items()
        if k not in poprzednie and v["status"] != "reg-active" and interesujacy(v)
    ]

    def bylo_wolne(p):
        # stan zapisany przez starszą wersję bota nie ma pola "wolne"
        return p.get("wolne", p.get("status") == "available")

    zwolnione = [
        etykieta(v) for k, v in teraz.items()
        if k in poprzednie
        and "status" in poprzednie[k]
        and v["wolne"]
        and not bylo_wolne(poprzednie[k])
        and interesujacy(v)
    ]

    if pierwsze_uruchomienie:
        powiadom(
            "Bot Braterstwo działa ✅",
            f"Obserwuję {FILTR_RODZAJ or 'wszystkie'} / {FILTR_MIEJSCE or 'wszystkie miejsca'}. "
            f"Widzę teraz {len(teraz)} terminów. Dam znać, gdy pojawi się nowy.",
            priorytet="default",
            tagi="white_check_mark",
        )
    else:
        if nowe:
            powiadom(
                f"Nowy termin szkolenia! ({len(nowe)})",
                "\n".join(nowe),
                priorytet="urgent",
                tagi="rotating_light",
            )
        if zwolnione:
            powiadom(
                f"Zwolniło się miejsce! ({len(zwolnione)})",
                "\n".join(zwolnione),
                priorytet="urgent",
                tagi="rotating_light",
            )

    if pierwsze_uruchomienie or teraz != poprzednie or "ostatni_blad" in stan or "bledy_z_rzedu" in stan:
        zapisz_stan({"terminy": teraz})
    print(f"OK – {len(teraz)} terminów, nowych: {len(nowe)}, zwolnionych: {len(zwolnione)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
