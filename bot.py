#!/usr/bin/env python3
"""
Bot Braterstwo – powiadamia o nowych terminach szkoleń na braterstwo.eu/szkolenia.

Działanie (jedno uruchomienie = jedno sprawdzenie):
  1. loguje się na braterstwo.eu Twoim kontem,
  2. czyta kafelki szkoleń (np. "Kolekcja / 02 gru (śr): 266zł / 08:30 - 15:00 / Waldorffa"),
  3. porównuje z poprzednim stanem (plik stan.json),
  4. gdy pojawi się nowy termin albo zmieni się wygląd/status kafelka
     (np. zwolni się miejsce) – wysyła powiadomienie na telefon przez ntfy.sh.

Konfiguracja przez zmienne środowiskowe:
  BRATERSTWO_LOGIN   – e-mail / login do braterstwa (wymagane)
  BRATERSTWO_HASLO   – hasło (wymagane)
  NTFY_TOPIC         – nazwa Twojego kanału w aplikacji ntfy (wymagane)
  FILTR_RODZAJ       – rodzaj szkolenia, domyślnie "Kolekcja" (puste = wszystkie)
  FILTR_MIEJSCE      – miejsce, domyślnie "Waldorffa" (puste = wszystkie)
  NTFY_SERVER        – domyślnie https://ntfy.sh
  STAN_PLIK          – domyślnie stan.json obok skryptu
"""

import hashlib
import json
import os
import re
import sys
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
def _kafelek(wezel):
    """Wspina się od tekstu z datą do najmniejszego elementu, który zawiera cały kafelek."""
    el = wezel.parent
    while el is not None and el.name not in ("body", "html"):
        tekst = " ".join(el.get_text(" ", strip=True).split())
        if RE_GODZINY.search(tekst) and len(RE_DATA.findall(tekst)) == 1:
            # czy rodzic nadal zawiera tylko ten jeden kafelek?
            rodzic = el.parent
            if rodzic is not None:
                t2 = " ".join(rodzic.get_text(" ", strip=True).split())
                if len(RE_DATA.findall(t2)) == 1 and len(t2) < 250:
                    el = rodzic
                    continue
            return el
        el = el.parent
    return None


def parsuj(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    terminy = {}
    widziane = set()
    for wezel in soup.find_all(string=RE_DATA):
        k = _kafelek(wezel)
        if k is None or id(k) in widziane:
            continue
        widziane.add(id(k))
        linie = [l.strip() for l in k.get_text("\n", strip=True).split("\n") if l.strip()]
        tekst = " ".join(linie)
        m = RE_DATA.search(tekst)
        g = RE_GODZINY.search(tekst)
        if not m or not g:
            continue
        idx = next((i for i, l in enumerate(linie) if RE_DATA.search(l)), 0)
        rodzaj = linie[idx - 1] if idx > 0 else ""
        reszta = [l for l in linie[idx + 1:] if not RE_GODZINY.fullmatch(l)]
        miejsce = reszta[-1] if reszta else ""

        if FILTR_RODZAJ and FILTR_RODZAJ.lower() not in rodzaj.lower():
            continue
        if FILTR_MIEJSCE and FILTR_MIEJSCE.lower() not in miejsce.lower():
            continue

        data = f"{int(m.group(1)):02d} {m.group(2).lower()} ({m.group(3)})"
        cena = re.sub(r"\s", "", m.group(4)) + "zł"
        godziny = re.sub(r"\s", "", g.group(0)).replace("-", " - ")
        klucz = f"{rodzaj}|{data}|{godziny}|{miejsce}"

        # "wygląd" kafelka: klasy, styl i link – zmiana zwykle = zmiana dostępności
        czesci = []
        for el in [k] + k.find_all(True):
            czesci.append(" ".join(el.get("class", [])))
            czesci.append(el.get("style", ""))
            if el.name == "a":
                czesci.append(el.get("href", ""))
        wyglad = hashlib.sha1("|".join(czesci).encode()).hexdigest()[:12]

        terminy[klucz] = {
            "opis": f"{rodzaj} – {data}, {godziny}, {miejsce}, {cena}",
            "wyglad": wyglad,
            "tekst": tekst,
        }
    return terminy


# ---------------------------------------------------------------- stan
def wczytaj_stan() -> dict:
    if STAN_PLIK.exists():
        return json.loads(STAN_PLIK.read_text(encoding="utf-8"))
    return {}


def zapisz_stan(stan: dict) -> None:
    STAN_PLIK.write_text(json.dumps(stan, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")


def zglos_blad(stan: dict, komunikat: str) -> None:
    """Powiadamia o błędzie tylko raz (dopóki się nie zmieni), żeby nie spamować co 15 min."""
    print("BŁĄD – szczegóły w powiadomieniu na telefonie", file=sys.stderr)
    if stan.get("ostatni_blad") != komunikat:
        powiadom("Bot Braterstwo – problem", komunikat, priorytet="default", tagi="warning")
        stan["ostatni_blad"] = komunikat
        zapisz_stan(stan)


# ---------------------------------------------------------------- główna logika
def main() -> int:
    stan = wczytaj_stan()
    if not (LOGIN and HASLO):
        print("Ustaw BRATERSTWO_LOGIN i BRATERSTWO_HASLO", file=sys.stderr)
        return 2

    s = requests.Session()
    s.headers["User-Agent"] = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    )
    try:
        zaloguj(s)
        r = s.get(URL_SZKOLENIA, timeout=30)
        r.raise_for_status()
    except Exception as e:  # noqa: BLE001
        zglos_blad(stan, f"Nie udało się pobrać strony: {e}")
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

    nowe = [v["opis"] for k, v in teraz.items() if k not in poprzednie]
    zmienione = [
        v["opis"] for k, v in teraz.items()
        if k in poprzednie and poprzednie[k].get("wyglad") != v["wyglad"]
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
        if zmienione:
            powiadom(
                "Zmiana w terminie – może wolne miejsce?",
                "\n".join(zmienione),
                priorytet="high",
                tagi="eyes",
            )

    if pierwsze_uruchomienie or teraz != poprzednie or "ostatni_blad" in stan:
        zapisz_stan({"terminy": teraz})
    print(f"OK – {len(teraz)} terminów, nowych: {len(nowe)}, zmienionych: {len(zmienione)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
