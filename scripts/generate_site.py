#!/usr/bin/env python3
"""Generator statycznej strony HTML i wykresów PNG z kursami NBP dla GitHub Pages.

Wczytuje pliki CSV z katalogu ``dane/`` (utworzone przez ``scripts/fetch_nbp.py``
i ``scripts/backfill.py``), generuje minimalistyczne, redakcyjne wykresy PNG
(``matplotlib``, 180 DPI) oraz buduje stronę ``index.html`` z interaktywnymi wykresami,
przelicznikiem, sortowalną tabelą kursów i historią notowań. Dane wykresów są osadzone
w stronie, a kroje pisma i pliki CSV leżą obok niej, więc strona nie pobiera nic z zewnątrz.

Domyślnie zapisuje gotową stronę do katalogu ``_site/`` (publikowanego jako artefakt
GitHub Pages przez ``actions/deploy-pages``), dzięki czemu nie narusza plików
dokumentacji w ``docs/`` ani nie zaśmieca historii Git plikami binarnymi PNG.

Przykłady::

    python scripts/generate_site.py
    python scripts/generate_site.py --wyjscie _site
    python scripts/generate_site.py --dane dane --wyjscie _site --szablony templates
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import json
import shutil
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from string import Template
from typing import Dict, List, Optional, Sequence, Tuple

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - Python < 3.9
    ZoneInfo = None  # type: ignore[assignment]

try:
    from fetch_nbp import KATALOG_DANYCH, WALUTY_DOMYSLNE, ZLOTO, wczytaj_csv
except ImportError:  # uruchomienie jako pakiet scripts.generate_site
    from scripts.fetch_nbp import KATALOG_DANYCH, WALUTY_DOMYSLNE, ZLOTO, wczytaj_csv

# --------------------------------------------------------------------------- konfiguracja

KATALOG_PROJEKTU = Path(__file__).resolve().parent.parent
KATALOG_WYJSCIA_DOMYSLNY = KATALOG_PROJEKTU / "_site"
KATALOG_SZABLONOW_DOMYSLNY = KATALOG_PROJEKTU / "templates"
DOMYSLNY_URL_REPO = "https://github.com/Kisonam/kursy-nbp"

PROG_ALERTU_PROC = 1.0  # próg wyróżnienia dużej zmiany dziennej (%)
WYKRES_DPI = 180

HISTORIA_WIDOCZNE = 10  # wiersze tabeli notowań widoczne od razu
HISTORIA_MAKS = 60  # wiersze dostępne po rozwinięciu (pełne dane są w CSV)

# Styl wykresów PNG
TLO_WYKRESU = "#ffffff"
SIATKA_Y = "#ecece7"
OS_DOLNA = "#d4d4ce"
TEKST_OSI = "#6b7280"
TEKST_LEGENDY = "#374151"

METADANE_INSTRUMENTOW: Dict[str, Tuple[str, str, str, int, str]] = {
    # klucz: (kod, nazwa polska, jednostka, miejsca po przecinku, kolor hex)
    "eur": ("EUR", "Euro", "PLN", 4, "#16558c"),
    "usd": ("USD", "Dolar amerykański", "PLN", 4, "#29a288"),
    "chf": ("CHF", "Frank szwajcarski", "PLN", 4, "#ec6d3d"),
    "gbp": ("GBP", "Funt szterling", "PLN", 4, "#894ed6"),
    "czk": ("CZK", "Korona czeska", "PLN", 4, "#1e6f78"),
    "jpy": ("JPY", "Jen japoński", "PLN", 4, "#8c4a6b"),
    "nok": ("NOK", "Korona norweska", "PLN", 4, "#3b5998"),
    "sek": ("SEK", "Korona szwedzka", "PLN", 4, "#2f6f4e"),
    ZLOTO: ("ZŁOTO", "Złoto (1 g, próba 1000)", "PLN/g", 2, "#8d5e00"),
}

KOLORY_ZAPASOWE: Tuple[str, ...] = ("#16558c", "#29a288", "#ec6d3d", "#894ed6", "#8d5e00")


# Te same serie na ciemnym tle. Obie palety (EUR, USD, CHF, GBP, złoto) są rozróżnialne
# przy zaburzeniach widzenia barw; po zmianie koloru trzeba to sprawdzić ponownie.
KOLORY_CIEMNE: Dict[str, str] = {
    "eur": "#339fee",
    "usd": "#1b825f",
    "chf": "#d63a00",
    "gbp": "#8347cf",
    ZLOTO: "#ba9c20",
}

MIESIACE: Tuple[str, ...] = (
    "stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca",
    "lipca", "sierpnia", "września", "października", "listopada", "grudnia",
)
DNI_TYGODNIA: Tuple[str, ...] = ("pn.", "wt.", "śr.", "czw.", "pt.", "sob.", "niedz.")


# --------------------------------------------------------------------------- model danych


@dataclass(frozen=True)
class SeriaDanych:
    """Uporządkowany szereg czasowy pojedynczego instrumentu (waluty lub złota)."""

    klucz: str
    kod: str
    nazwa: str
    jednostka: str
    miejsca: int
    kolor: str
    czy_zloto: bool
    daty: Tuple[dt.date, ...]
    wartosci: Tuple[Decimal, ...]

    @property
    def pierwsza_data(self) -> dt.date:
        return self.daty[0]

    @property
    def ostatnia_data(self) -> dt.date:
        return self.daty[-1]

    @property
    def ostatnia_wartosc(self) -> Decimal:
        return self.wartosci[-1]

    @property
    def poprzednia_wartosc(self) -> Optional[Decimal]:
        return self.wartosci[-2] if len(self.wartosci) >= 2 else None

    @property
    def zmiana_bezwzgledna(self) -> Optional[Decimal]:
        pop = self.poprzednia_wartosc
        if pop is None:
            return None
        return self.ostatnia_wartosc - pop

    @property
    def zmiana_procentowa(self) -> Optional[float]:
        pop = self.poprzednia_wartosc
        if pop is None or pop == 0:
            return None
        return float((self.ostatnia_wartosc - pop) / pop * Decimal(100))

    @property
    def minimum(self) -> Tuple[dt.date, Decimal]:
        return min(zip(self.daty, self.wartosci), key=lambda para: para[1])

    @property
    def maksimum(self) -> Tuple[dt.date, Decimal]:
        return max(zip(self.daty, self.wartosci), key=lambda para: para[1])

    @property
    def srednia(self) -> Decimal:
        return sum(self.wartosci, Decimal(0)) / Decimal(len(self.wartosci))

    @property
    def liczba_notowan(self) -> int:
        return len(self.wartosci)

    @property
    def pozycja_w_zakresie(self) -> float:
        """Położenie ostatniej wartości w przedziale [min, max] wyrażone w procentach (0–100)."""
        _, min_val = self.minimum
        _, max_val = self.maksimum
        if max_val <= min_val:
            return 50.0
        proc = float((self.ostatnia_wartosc - min_val) / (max_val - min_val) * Decimal(100))
        return max(0.0, min(100.0, proc))


# --------------------------------------------------------------------------- wczytywanie i formatowanie


def aktualny_czas_pl() -> str:
    """Bieżąca data i godzina w strefie Europe/Warsaw (lub UTC jako zapasowa)."""
    if ZoneInfo is not None:
        try:
            teraz = dt.datetime.now(ZoneInfo("Europe/Warsaw"))
            return f"{data_slownie(teraz.date())}, {teraz:%H:%M}"
        except Exception:
            pass
    teraz = dt.datetime.now(dt.timezone.utc)
    return f"{data_slownie(teraz.date())}, {teraz:%H:%M} UTC"


def _kolejnosc_plikow(katalog_danych: Path) -> List[Path]:
    """Zwraca pliki CSV w kolejności: domyślne waluty, inne waluty alfabetycznie, złoto na końcu."""
    wszystkie = {p.stem.lower(): p for p in sorted(katalog_danych.glob("*.csv"))}
    wynik: List[Path] = []
    for kod in WALUTY_DOMYSLNE:
        if kod in wszystkie:
            wynik.append(wszystkie.pop(kod))
    zloto_plik = wszystkie.pop(ZLOTO, None)
    for kod in sorted(wszystkie):
        wynik.append(wszystkie[kod])
    if zloto_plik is not None:
        wynik.append(zloto_plik)
    return wynik


def wczytaj_serie(katalog_danych: Path) -> List[SeriaDanych]:
    """Wczytuje wszystkie niepuste pliki CSV z katalogu ``dane/``."""
    serie: List[SeriaDanych] = []
    indeks_zapasowy = 0
    for sciezka in _kolejnosc_plikow(katalog_danych):
        klucz = sciezka.stem.lower()
        wiersze = wczytaj_csv(sciezka)
        if not wiersze:
            continue
        posortowane = sorted(wiersze.items())
        daty = tuple(d for d, _ in posortowane)
        wartosci = tuple(w for _, w in posortowane)

        if klucz in METADANE_INSTRUMENTOW:
            kod, nazwa, jednostka, miejsca, kolor = METADANE_INSTRUMENTOW[klucz]
        else:
            kod = klucz.upper()
            nazwa = f"Waluta {kod}"
            jednostka = "PLN"
            miejsca = 4
            kolor = KOLORY_ZAPASOWE[indeks_zapasowy % len(KOLORY_ZAPASOWE)]
            indeks_zapasowy += 1

        serie.append(
            SeriaDanych(
                klucz=klucz,
                kod=kod,
                nazwa=nazwa,
                jednostka=jednostka,
                miejsca=miejsca,
                kolor=kolor,
                czy_zloto=(klucz == ZLOTO),
                daty=daty,
                wartosci=wartosci,
            )
        )
    return serie


def formatuj_liczbe(wartosc: Decimal, miejsca: int) -> str:
    """Formatuje liczbę po polsku (przecinek dziesiętny, spacja nierozdzielająca jako separator tysięcy)."""
    tekst = f"{wartosc:,.{miejsca}f}"
    return tekst.replace(",", "\u00a0").replace(".", ",")


def formatuj_zmiane_bezwzgledna(zmiana: Optional[Decimal], miejsca: int) -> Tuple[str, str]:
    """Zwraca ``(tekst, klasa_css)`` dla dziennej zmiany kwotowej."""
    if zmiana is None:
        return "—", "delta-flat"
    if zmiana > 0:
        znak, klasa = "+", "delta-up"
    elif zmiana < 0:
        znak, klasa = "−", "delta-down"
    else:
        znak, klasa = "", "delta-flat"
    kwota = formatuj_liczbe(abs(zmiana), miejsca)
    return f"{znak}{kwota}", klasa


def formatuj_zmiane_procentowa(zmiana_proc: Optional[float]) -> Tuple[str, str, bool]:
    """Zwraca ``(etykieta, klasa_chg, czy_alert)`` dla dziennej zmiany procentowej."""
    if zmiana_proc is None:
        return "—", "chg-flat", False
    czy_alert = abs(zmiana_proc) > PROG_ALERTU_PROC
    if abs(zmiana_proc) < 0.005:
        return "0,00%", "chg-flat", False
    liczba = f"{abs(zmiana_proc):.2f}".replace(".", ",")
    if zmiana_proc > 0:
        return f"+{liczba}%", "chg-up", czy_alert
    return f"−{liczba}%", "chg-down", czy_alert


# --------------------------------------------------------------------------- wykresy (matplotlib - styl redakcyjny)


def _importuj_matplotlib():
    """Leniwy import matplotlib z nieinteraktywnym backendem Agg (działa bez GUI)."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.dates as mdates
        import matplotlib.pyplot as plt
        import matplotlib.ticker as mticker
    except ImportError as exc:
        raise RuntimeError(
            "Brak biblioteki matplotlib. Zainstaluj ją poleceniem: python -m pip install matplotlib"
        ) from exc
    return plt, mdates, mticker


def _stylizuj_os_redakcyjnie(ax, mdates, mticker, format_y: str, maks_etykiet_x: int = 6) -> None:
    """Minimalistyczny styl wykresu: tylko pozioma siatka, brak górnej/prawej/lewej ramki, poziome daty."""
    ax.set_facecolor(TLO_WYKRESU)
    ax.grid(True, axis="y", linestyle="-", linewidth=0.75, color=SIATKA_Y)
    ax.grid(False, axis="x")
    ax.set_axisbelow(True)

    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_visible(False)
    ax.spines["bottom"].set_color(OS_DOLNA)
    ax.spines["bottom"].set_linewidth(0.85)

    ax.tick_params(axis="y", length=0, pad=8, colors=TEKST_OSI, labelsize=8.8)
    ax.tick_params(axis="x", length=3, width=0.8, color=OS_DOLNA, labelcolor=TEKST_OSI, labelsize=8.5, pad=6)

    ax.xaxis.set_major_locator(mdates.AutoDateLocator(minticks=4, maxticks=maks_etykiet_x))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d.%m.%y"))
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: (format_y % v).replace(".", ",")))
    ax.margins(x=0.02)


def _dodaj_legende_nad_wykresem(ax, ncol: int, fontsize: float = 8.6) -> None:
    legenda = ax.legend(
        loc="lower left",
        bbox_to_anchor=(0.0, 1.02),
        frameon=False,
        ncol=ncol,
        fontsize=fontsize,
        handlelength=1.4,
        handletextpad=0.5,
        columnspacing=1.5,
        borderaxespad=0.0,
    )
    for tekst in legenda.get_texts():
        tekst.set_color(TEKST_LEGENDY)


def rysuj_wykres_walut(waluty: Sequence[SeriaDanych], sciezka: Path) -> None:
    """Zbiorczy wykres średnich kursów wszystkich walut (PLN) bez zbędnej oprawy."""
    plt, mdates, mticker = _importuj_matplotlib()
    fig, ax = plt.subplots(figsize=(10.6, 4.1), dpi=WYKRES_DPI)
    fig.patch.set_facecolor(TLO_WYKRESU)

    for seria in waluty:
        y = [float(w) for w in seria.wartosci]
        etykieta = f"{seria.kod}  {formatuj_liczbe(seria.ostatnia_wartosc, seria.miejsca)} PLN"
        ax.plot(seria.daty, y, color=seria.kolor, linewidth=1.8, label=etykieta, zorder=4)
        ax.scatter(
            [seria.ostatnia_data],
            [y[-1]],
            color=seria.kolor,
            edgecolor="#ffffff",
            linewidth=1.1,
            s=32,
            zorder=5,
        )

    _stylizuj_os_redakcyjnie(ax, mdates, mticker, "%.2f", maks_etykiet_x=6)
    ymin, ymax = ax.get_ylim()
    rozstep = (ymax - ymin) or 0.1
    ax.set_ylim(ymin - rozstep * 0.06, ymax + rozstep * 0.08)
    _dodaj_legende_nad_wykresem(ax, ncol=min(4, max(1, len(waluty))), fontsize=8.8)

    fig.tight_layout()
    fig.savefig(sciezka, dpi=WYKRES_DPI, bbox_inches="tight", facecolor=TLO_WYKRESU)
    plt.close(fig)


def rysuj_wykres_zmian_procentowych(serie: Sequence[SeriaDanych], sciezka: Path) -> None:
    """Wykres względnej zmiany procentowej (pierwsze notowanie = 0%) dla walut i złota."""
    plt, mdates, mticker = _importuj_matplotlib()
    fig, ax = plt.subplots(figsize=(10.6, 4.1), dpi=WYKRES_DPI)
    fig.patch.set_facecolor(TLO_WYKRESU)

    ax.axhline(0.0, color="#9ca3af", linestyle="--", linewidth=0.9, zorder=2)

    for seria in serie:
        baza = float(seria.wartosci[0])
        if baza == 0:
            continue
        zmiany = [(float(w) / baza - 1.0) * 100.0 for w in seria.wartosci]
        ostatnia_zmiana = f"{zmiany[-1]:+.1f}%".replace(".", ",")
        styl = "--" if seria.czy_zloto else "-"
        ax.plot(
            seria.daty,
            zmiany,
            color=seria.kolor,
            linewidth=1.85 if seria.czy_zloto else 1.7,
            linestyle=styl,
            label=f"{seria.kod} ({ostatnia_zmiana})",
            zorder=4,
        )
        ax.scatter(
            [seria.ostatnia_data],
            [zmiany[-1]],
            color=seria.kolor,
            edgecolor="#ffffff",
            linewidth=1.0,
            s=28,
            zorder=5,
        )

    _stylizuj_os_redakcyjnie(ax, mdates, mticker, "%+.1f%%", maks_etykiet_x=6)
    ymin, ymax = ax.get_ylim()
    rozstep = (ymax - ymin) or 1.0
    ax.set_ylim(ymin - rozstep * 0.08, ymax + rozstep * 0.08)
    _dodaj_legende_nad_wykresem(ax, ncol=min(5, max(1, len(serie))), fontsize=8.6)

    fig.tight_layout()
    fig.savefig(sciezka, dpi=WYKRES_DPI, bbox_inches="tight", facecolor=TLO_WYKRESU)
    plt.close(fig)


def rysuj_wykres_pojedynczy(seria: SeriaDanych, sciezka: Path, szeroki: bool = False) -> None:
    """Redakcyjny wykres jednej serii (bez duplikowanego tytułu, legenda nad wykresem)."""
    plt, mdates, mticker = _importuj_matplotlib()
    rozmiar = (10.6, 3.6) if szeroki else (6.4, 3.2)
    fig, ax = plt.subplots(figsize=rozmiar, dpi=WYKRES_DPI)
    fig.patch.set_facecolor(TLO_WYKRESU)

    y = [float(w) for w in seria.wartosci]
    ymin_val = min(y)
    ymax_val = max(y)
    rozstep = (ymax_val - ymin_val) or (abs(ymax_val) * 0.05) or 0.1
    y_dol = ymin_val - rozstep * 0.12
    y_gora = ymax_val + rozstep * 0.12

    ax.plot(seria.daty, y, color=seria.kolor, linewidth=1.8, zorder=4)
    ax.fill_between(seria.daty, y, y_dol, color=seria.kolor, alpha=0.055, zorder=2)

    srednia_f = float(seria.srednia)
    ax.axhline(
        srednia_f,
        color="#9ca3af",
        linestyle=":",
        linewidth=1.1,
        zorder=3,
        label=f"Śr. {formatuj_liczbe(seria.srednia, seria.miejsca)}",
    )

    min_data, min_val = seria.minimum
    max_data, max_val = seria.maksimum
    ax.scatter(
        [min_data],
        [float(min_val)],
        color="#b42318",
        edgecolor="#ffffff",
        linewidth=1.0,
        s=32,
        zorder=6,
        label=f"Min {formatuj_liczbe(min_val, seria.miejsca)}",
    )
    ax.scatter(
        [max_data],
        [float(max_val)],
        color="#0d6e4f",
        edgecolor="#ffffff",
        linewidth=1.0,
        s=32,
        zorder=6,
        label=f"Max {formatuj_liczbe(max_val, seria.miejsca)}",
    )
    ax.scatter(
        [seria.ostatnia_data],
        [float(seria.ostatnia_wartosc)],
        color=seria.kolor,
        edgecolor="#ffffff",
        linewidth=1.3,
        s=44,
        zorder=7,
        label=f"Ost. {formatuj_liczbe(seria.ostatnia_wartosc, seria.miejsca)}",
    )

    if seria.miejsca <= 2:
        format_y = f"%.{seria.miejsca}f"
    else:
        format_y = "%.3f" if rozstep < 0.15 else "%.2f"

    _stylizuj_os_redakcyjnie(ax, mdates, mticker, format_y, maks_etykiet_x=6 if szeroki else 5)
    ax.set_ylim(y_dol, y_gora)
    _dodaj_legende_nad_wykresem(ax, ncol=4 if szeroki else 2, fontsize=8.2)

    fig.tight_layout()
    fig.savefig(sciezka, dpi=WYKRES_DPI, bbox_inches="tight", facecolor=TLO_WYKRESU)
    plt.close(fig)


# --------------------------------------------------------------------------- generowanie HTML


def _e(tekst: object) -> str:
    return html.escape(str(tekst))


def data_slownie(data: dt.date) -> str:
    """Data w pełnym zapisie, np. ``31 grudnia 2026``."""
    return f"{data.day} {MIESIACE[data.month - 1]} {data.year}"


def data_krotko(data: dt.date) -> str:
    """Data w zapisie liczbowym, np. ``31.12.2026``."""
    return data.strftime("%d.%m.%Y")


def _buduj_style_serii(serie: Sequence[SeriaDanych]) -> str:
    """Kolory serii jako zmienne CSS: osobny zestaw dla jasnego i ciemnego motywu."""
    jasne = "".join(f"--s-{s.klucz}:{s.kolor};" for s in serie)
    ciemne = "".join(f"--s-{s.klucz}:{KOLORY_CIEMNE.get(s.klucz, s.kolor)};" for s in serie)
    return f":root{{{jasne}}}:root[data-theme=dark]{{{ciemne}}}"


def _buduj_dane_json(serie: Sequence[SeriaDanych]) -> str:
    """Dane wykresów osadzane w stronie (działa także po otwarciu pliku z dysku)."""
    dane = [
        {
            "klucz": s.klucz,
            "kod": s.kod,
            "nazwa": s.nazwa,
            "jednostka": s.jednostka,
            "miejsca": s.miejsca,
            "zloto": s.czy_zloto,
            "daty": [d.isoformat() for d in s.daty],
            "wartosci": [float(w) for w in s.wartosci],
        }
        for s in serie
    ]
    # "<" jest kodowane, żeby treść danych nie mogła zamknąć znacznika <script>.
    return json.dumps(dane, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def _buduj_sparkline_svg(seria: SeriaDanych, maks_punktow: int = 30) -> str:
    """Cienka linia trendu SVG z ostatnich 30 sesji."""
    wartosci = [float(w) for w in seria.wartosci[-maks_punktow:]]
    if len(wartosci) == 1:
        wartosci = wartosci * 2
    szer, wys, margines = 120.0, 32.0, 3.0
    ymin, ymax = min(wartosci), max(wartosci)
    zakres = (ymax - ymin) or 1.0
    krok = szer / (len(wartosci) - 1)
    punkty = " ".join(
        f"{i * krok:.1f},{wys - margines - (v - ymin) / zakres * (wys - 2 * margines):.1f}"
        for i, v in enumerate(wartosci)
    )
    return (
        f'<svg class="spark" viewBox="0 0 {szer:.0f} {wys:.0f}" preserveAspectRatio="none" aria-hidden="true">'
        f'<polyline points="{punkty}" style="stroke:var(--s-{_e(seria.klucz)})"/></svg>'
    )


def _buduj_zmiane(seria: SeriaDanych) -> str:
    """Dzienna zmiana procentowa ze strzałką; kierunek nie jest przekazywany samym kolorem."""
    tekst, klasa, _ = formatuj_zmiane_procentowa(seria.zmiana_procentowa)
    kierunek = klasa.replace("chg-", "")
    return f'<span class="delta {kierunek}">{_e(tekst)}</span>'


def _buduj_alert(seria: SeriaDanych) -> str:
    _, _, czy_alert = formatuj_zmiane_procentowa(seria.zmiana_procentowa)
    if not czy_alert:
        return ""
    prog = f"{PROG_ALERTU_PROC:g}".replace(".", ",")
    return f'<span class="flag" title="Zmiana dzienna przekroczyła {prog}%">ponad {prog}%</span>'


def _buduj_kafelki(serie: Sequence[SeriaDanych]) -> str:
    """Kafelki kursów: jednocześnie podsumowanie dnia i przełącznik głównego wykresu."""
    najnowsza = max(s.ostatnia_data for s in serie)
    wynik: List[str] = []
    for i, s in enumerate(serie):
        # Datę pokazujemy tylko wtedy, gdy seria jest starsza niż reszta.
        opozniona = (
            f'<span class="tile-stale">z {data_krotko(s.ostatnia_data)}</span>' if s.ostatnia_data < najnowsza else ""
        )
        nazwa = "1 g, próba 1000" if s.czy_zloto else s.nazwa
        kod = "Złoto" if s.czy_zloto else s.kod
        wynik.append(
            f'<button type="button" class="tile" role="tab" id="tab-{_e(s.klucz)}" data-series="{_e(s.klucz)}" '
            f'aria-selected="{"true" if i == 0 else "false"}" aria-controls="panel-wykres" tabindex="{0 if i == 0 else -1}">'
            f'<span class="tile-id"><i class="dot" style="background:var(--s-{_e(s.klucz)})"></i>'
            f'<b>{_e(kod)}</b><span class="tile-name">{_e(nazwa)}</span></span>'
            f'<span class="tile-price">{_e(formatuj_liczbe(s.ostatnia_wartosc, s.miejsca))}'
            f'<small>{_e(s.jednostka)}</small></span>'
            f'<span class="tile-foot">{_buduj_zmiane(s)}{_buduj_alert(s)}{opozniona}</span>'
            f"{_buduj_sparkline_svg(s)}"
            f"</button>"
        )
    return "\n          ".join(wynik)


def _buduj_wiersze_tabeli(serie: Sequence[SeriaDanych]) -> str:
    wiersze: List[str] = []
    for s in serie:
        min_data, min_val = s.minimum
        max_data, max_val = s.maksimum
        zmiana_kwota, _ = formatuj_zmiane_bezwzgledna(s.zmiana_bezwzgledna, s.miejsca)
        kurs = formatuj_liczbe(s.ostatnia_wartosc, s.miejsca)
        min_txt = formatuj_liczbe(min_val, s.miejsca)
        max_txt = formatuj_liczbe(max_val, s.miejsca)
        sort_proc = f"{s.zmiana_procentowa:.6f}" if s.zmiana_procentowa is not None else "0"
        kod = "Złoto" if s.czy_zloto else s.kod
        nazwa = "1 g, próba 1000" if s.czy_zloto else s.nazwa
        wiersze.append(
            f"<tr>"
            f'<th scope="row" data-sort-val="{_e(kod)}"><span class="inst"><i class="dot" style="background:var(--s-{_e(s.klucz)})"></i>'
            f"<span><b>{_e(kod)}</b><small>{_e(nazwa)}</small></span></span></th>"
            f'<td class="num" data-label="Kurs" data-sort-val="{float(s.ostatnia_wartosc):.6f}">'
            f'<button type="button" class="copy" data-copy-value="{_e(kurs)}" data-copy-label="{_e(f"{kod} {kurs}")}" '
            f'title="Kopiuj kurs" aria-label="Kopiuj kurs {_e(kod)}: {_e(kurs)} {_e(s.jednostka)}">'
            f"{_e(kurs)}<small>{_e(s.jednostka)}</small></button></td>"
            f'<td class="num" data-label="Zmiana dzienna" data-sort-val="{sort_proc}">'
            f'<span class="chg">{_buduj_zmiane(s)}<small>{_e(zmiana_kwota)}</small></span></td>'
            f'<td class="range-cell" data-label="Zakres w okresie" data-sort-val="{s.pozycja_w_zakresie:.2f}">'
            f'<span class="range" title="Minimum {min_data:%d.%m.%Y}, maksimum {max_data:%d.%m.%Y}">'
            f"<span>{_e(min_txt)}</span>"
            f'<span class="range-track"><i style="left:{s.pozycja_w_zakresie:.1f}%;background:var(--s-{_e(s.klucz)})"></i></span>'
            f"<span>{_e(max_txt)}</span></span></td>"
            f'<td class="num" data-label="Średnia" data-sort-val="{float(s.srednia):.6f}">{_e(formatuj_liczbe(s.srednia, s.miejsca))}</td>'
            f'<td class="num" data-label="Notowanie z">{data_krotko(s.ostatnia_data)}</td>'
            f'<td class="num" data-label="Sesje" data-sort-val="{s.liczba_notowan}">{s.liczba_notowan}</td>'
            f'<td class="file"><a href="dane/{_e(s.klucz)}.csv" download aria-label="Pobierz CSV: {_e(kod)}">CSV</a></td>'
            f"</tr>"
        )
    return "\n              ".join(wiersze)


def _buduj_historie(serie: Sequence[SeriaDanych]) -> Tuple[str, str, int]:
    """Zwraca ``(nagłówki, wiersze, liczba_sesji)`` tabeli ostatnich notowań (od najnowszych)."""
    mapy = [dict(zip(s.daty, s.wartosci)) for s in serie]
    poprzednie = [dict(zip(s.daty[1:], s.wartosci)) for s in serie]
    daty = sorted({d for s in serie for d in s.daty}, reverse=True)[:HISTORIA_MAKS]

    naglowki = "".join(
        f'<th scope="col" class="num">{_e("Złoto" if s.czy_zloto else s.kod)}<small>{_e(s.jednostka)}</small></th>'
        for s in serie
    )
    wiersze: List[str] = []
    for i, d in enumerate(daty):
        komorki: List[str] = []
        for s, mapa, pop in zip(serie, mapy, poprzednie):
            wartosc = mapa.get(d)
            if wartosc is None:
                komorki.append('<td class="num">—</td>')
                continue
            przed = pop.get(d)
            kierunek = "flat" if przed is None or przed == wartosc else ("up" if wartosc > przed else "down")
            komorki.append(
                f'<td class="num"><span class="tick {kierunek}">{_e(formatuj_liczbe(wartosc, s.miejsca))}</span></td>'
            )
        ukryty = ' class="extra" hidden' if i >= HISTORIA_WIDOCZNE else ""
        wiersze.append(
            f'<tr{ukryty}><th scope="row"><time datetime="{d.isoformat()}">{data_krotko(d)}</time>'
            f"<small>{DNI_TYGODNIA[d.weekday()]}</small></th>{''.join(komorki)}</tr>"
        )
    return naglowki, "\n              ".join(wiersze), len(daty)


def _buduj_opcje_walut(serie: Sequence[SeriaDanych]) -> str:
    return "".join(
        f'<option value="{_e(s.klucz)}">{_e("Złoto (g)" if s.czy_zloto else s.kod)}</option>' for s in serie
    )


def _hash_pliku(sciezka: Path) -> str:
    """Krótki skrót SHA-256 pliku do unieważniania pamięci podręcznej przeglądarki."""
    return hashlib.sha256(sciezka.read_bytes()).hexdigest()[:8] if sciezka.exists() else "1"


def _kopiuj_zasoby(katalog_szablonow: Path, katalog_danych: Path, katalog_wyjscia: Path, serie: Sequence[SeriaDanych]) -> None:
    """Kopiuje style, skrypt, kroje pisma i pliki CSV obok strony (bez zewnętrznych zależności)."""
    pary = [(katalog_szablonow / n, katalog_wyjscia / n) for n in ("style.css", "app.js")]
    pary += [(p, katalog_wyjscia / "fonts" / p.name) for p in sorted((katalog_szablonow / "fonts").glob("*.*"))]
    pary += [
        (p, katalog_wyjscia / "dane" / p.name.lower())
        for p in _kolejnosc_plikow(katalog_danych)
        if p.stem.lower() in {s.klucz for s in serie}
    ]
    for zrodlo, cel in pary:
        if zrodlo.exists() and zrodlo.resolve() != cel.resolve():
            cel.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(zrodlo, cel)


def generuj_strone(
    katalog_danych: Path = KATALOG_DANYCH,
    katalog_wyjscia: Path = KATALOG_WYJSCIA_DOMYSLNY,
    katalog_szablonow: Path = KATALOG_SZABLONOW_DOMYSLNY,
    repo_url: str = DOMYSLNY_URL_REPO,
) -> int:
    """Generuje stronę i wykresy PNG w ``katalog_wyjscia``.

    Zapisuje wyłącznie własne pliki (``index.html``, ``style.css``, ``app.js``, ``fonts/``,
    ``dane/*.csv`` i ``wykresy/*.png``), nie usuwając innych plików w katalogu docelowym.
    """
    katalog_danych = Path(katalog_danych)
    serie = wczytaj_serie(katalog_danych)
    if not serie:
        print(f"Błąd: brak poprawnych plików CSV w katalogu {katalog_danych}", file=sys.stderr)
        return 1

    waluty = [s for s in serie if not s.czy_zloto]
    katalog_wyjscia = Path(katalog_wyjscia)
    katalog_wykresow = katalog_wyjscia / "wykresy"
    katalog_wykresow.mkdir(parents=True, exist_ok=True)

    # Wykresy PNG: do pobrania oraz jako wersja strony bez JavaScriptu.
    if waluty:
        rysuj_wykres_walut(waluty, katalog_wykresow / "waluty_wszystkie.png")
    rysuj_wykres_zmian_procentowych(serie, katalog_wykresow / "zmiana_procentowa.png")
    for s in serie:
        rysuj_wykres_pojedynczy(s, katalog_wykresow / f"{s.klucz}.png", szeroki=True)
    obrazy_zapasowe = "".join(
        f'<img src="wykresy/{_e(s.klucz)}.png" alt="Wykres: {_e(s.nazwa)}">' for s in serie
    )

    katalog_szablonow = Path(katalog_szablonow)
    szablon = Template((katalog_szablonow / "index.html").read_text(encoding="utf-8"))

    najstarsza = min(s.pierwsza_data for s in serie)
    najnowsza = max(s.ostatnia_data for s in serie)
    naglowki_historii, wiersze_historii, liczba_sesji = _buduj_historie(serie)

    tresc_html = szablon.substitute(
        repo_url=_e(repo_url.rstrip("/")),
        css_hash=_hash_pliku(katalog_szablonow / "style.css"),
        js_hash=_hash_pliku(katalog_szablonow / "app.js"),
        style_serii=_buduj_style_serii(serie),
        data_notowania=_e(data_slownie(najnowsza)),
        data_notowania_iso=najnowsza.isoformat(),
        zakres_danych=_e(f"{data_krotko(najstarsza)}–{data_krotko(najnowsza)}"),
        data_aktualizacji=_e(aktualny_czas_pl()),
        kafelki=_buduj_kafelki(serie),
        pierwsza_seria=_e(serie[0].klucz),
        opcje_walut=_buduj_opcje_walut(serie),
        wiersze_tabeli=_buduj_wiersze_tabeli(serie),
        naglowki_historii=naglowki_historii,
        wiersze_historii=wiersze_historii,
        liczba_sesji=liczba_sesji,
        obrazy_zapasowe=obrazy_zapasowe,
        dane_json=_buduj_dane_json(serie),
    )
    (katalog_wyjscia / "index.html").write_text(tresc_html, encoding="utf-8")
    _kopiuj_zasoby(katalog_szablonow, katalog_danych, katalog_wyjscia, serie)

    print(
        f"Wygenerowano stronę w {katalog_wyjscia}: "
        f"{len(serie)} serii (dane do {najnowsza.isoformat()}), "
        f"{len(list(katalog_wykresow.glob('*.png')))} wykresów PNG."
    )
    return 0


def parser_argumentow() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Generuje wykresy PNG (matplotlib) i stronę index.html z kursami NBP."
    )
    p.add_argument(
        "--dane",
        type=Path,
        default=KATALOG_DANYCH,
        help="katalog z plikami CSV (domyślnie: %(default)s)",
    )
    p.add_argument(
        "--wyjscie",
        type=Path,
        default=KATALOG_WYJSCIA_DOMYSLNY,
        help="katalog docelowy dla wygenerowanej strony (domyślnie: %(default)s)",
    )
    p.add_argument(
        "--szablony",
        type=Path,
        default=KATALOG_SZABLONOW_DOMYSLNY,
        help="katalog z plikami index.html, style.css i app.js (domyślnie: %(default)s)",
    )
    p.add_argument(
        "--repo-url",
        default=DOMYSLNY_URL_REPO,
        help="adres URL repozytorium GitHub wyświetlany na stronie",
    )
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = parser_argumentow().parse_args(argv)
    try:
        return generuj_strone(
            katalog_danych=args.dane,
            katalog_wyjscia=args.wyjscie,
            katalog_szablonow=args.szablony,
            repo_url=args.repo_url,
        )
    except RuntimeError as exc:
        print(f"Błąd: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
