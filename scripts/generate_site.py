#!/usr/bin/env python3
"""Generator statycznej strony HTML i wykresów PNG z kursami NBP dla GitHub Pages.

Wczytuje pliki CSV z katalogu ``dane/`` (utworzone przez ``scripts/fetch_nbp.py``
i ``scripts/backfill.py``), generuje minimalistyczne, redakcyjne wykresy PNG
(``matplotlib``, 180 DPI) oraz buduje stronę ``index.html`` z paskiem notowań,
sortowalną tabelą kursów ze wskaźnikiem pozycji w zakresie okresu i podglądem wykresów.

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

# Paleta instytucjonalna (stonowana, redakcyjna)
TLO_WYKRESU = "#ffffff"
SIATKA_Y = "#ecece7"
OS_DOLNA = "#d4d4ce"
TEKST_OSI = "#6b7280"
TEKST_LEGENDY = "#374151"

METADANE_INSTRUMENTOW: Dict[str, Tuple[str, str, str, int, str]] = {
    # klucz: (kod, nazwa polska, jednostka, miejsca po przecinku, kolor hex)
    "eur": ("EUR", "Euro", "PLN", 4, "#0f4c81"),
    "usd": ("USD", "Dolar amerykański", "PLN", 4, "#0d7a5f"),
    "chf": ("CHF", "Frank szwajcarski", "PLN", 4, "#6b4c9a"),
    "gbp": ("GBP", "Funt szterling", "PLN", 4, "#b83b5e"),
    "czk": ("CZK", "Korona czeska", "PLN", 4, "#1e6f78"),
    "jpy": ("JPY", "Jen japoński", "PLN", 4, "#8c4a6b"),
    "nok": ("NOK", "Korona norweska", "PLN", 4, "#3b5998"),
    "sek": ("SEK", "Korona szwedzka", "PLN", 4, "#2f6f4e"),
    ZLOTO: ("ZŁOTO", "Złoto (1 g, próba 1000)", "PLN/g", 2, "#9a6b16"),
}

KOLORY_ZAPASOWE: Tuple[str, ...] = ("#0f4c81", "#0d7a5f", "#6b4c9a", "#b83b5e", "#9a6b16")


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
            return teraz.strftime("%Y-%m-%d %H:%M %Z")
        except Exception:
            pass
    teraz = dt.datetime.now(dt.timezone.utc)
    return teraz.strftime("%Y-%m-%d %H:%M UTC")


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
    ax.yaxis.set_major_formatter(mticker.FormatStrFormatter(format_y))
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


# --------------------------------------------------------------------------- generowanie HTML + Sparklines


def _buduj_sparkline_svg(seria: SeriaDanych, maks_punktow: int = 30) -> str:
    """Minimalistyczny, cienki wykres trendu SVG (ostatnie 30 sesji)."""
    wartosci = [float(w) for w in seria.wartosci[-maks_punktow:]]
    szer = 160.0
    wys = 28.0
    pad_y = 4.0

    if len(wartosci) == 1:
        punkty = [(0.0, wys / 2.0), (szer, wys / 2.0)]
    else:
        ymin = min(wartosci)
        ymax = max(wartosci)
        zakres = (ymax - ymin) or 1.0
        krok_x = szer / (len(wartosci) - 1)
        punkty = [
            (
                i * krok_x,
                wys - pad_y - ((v - ymin) / zakres) * (wys - 2 * pad_y),
            )
            for i, v in enumerate(wartosci)
        ]

    punkty_linii = " ".join(f"{x:.1f},{y:.1f}" for x, y in punkty)
    ost_x, ost_y = punkty[-1]
    kolor = html.escape(seria.kolor)

    return (
        f'<svg class="sparkline" viewBox="0 0 {int(szer)} {int(wys)}" preserveAspectRatio="none" aria-hidden="true">'
        f'  <polyline points="{punkty_linii}" fill="none" stroke="{kolor}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>'
        f'  <circle cx="{ost_x:.1f}" cy="{ost_y:.1f}" r="2.4" fill="{kolor}"/>'
        f'</svg>'
    )


def _buduj_pasek_notowan(serie: Sequence[SeriaDanych]) -> str:
    fragmenty: List[str] = []
    for s in serie:
        wartosc_txt = html.escape(formatuj_liczbe(s.ostatnia_wartosc, s.miejsca))
        zmiana_proc_txt, klasa_chg, czy_alert = formatuj_zmiane_procentowa(s.zmiana_procentowa)
        alert_html = '<span class="chg-alert" title="Zmiana dzienna przekroczyła 1%">&gt;1%</span>' if czy_alert else ""
        spark_svg = _buduj_sparkline_svg(s)
        href = f"#chart-{html.escape(s.klucz)}"

        fragmenty.append(
            f'<a class="ticker-cell" href="{href}" data-jump-series="{html.escape(s.klucz)}">'
            f'  <div class="ticker-top">'
            f'    <span class="ticker-code-wrap">'
            f'      <span class="swatch" style="background:{html.escape(s.kolor)};"></span>'
            f'      <span class="ticker-code">{html.escape(s.kod)}</span>'
            f'    </span>'
            f'    <span class="ticker-name" title="{html.escape(s.nazwa)}">{html.escape(s.nazwa)}</span>'
            f'  </div>'
            f'  <div class="ticker-price-row">'
            f'    <span class="ticker-price">{wartosc_txt}</span>'
            f'    <span class="ticker-unit">{html.escape(s.jednostka)}</span>'
            f'  </div>'
            f'  <div class="ticker-spark">{spark_svg}</div>'
            f'  <div class="ticker-bottom">'
            f'    <span><span class="chg {klasa_chg}">{html.escape(zmiana_proc_txt)}</span>{alert_html}</span>'
            f'    <span class="ticker-date">{html.escape(s.ostatnia_data.isoformat())}</span>'
            f'  </div>'
            f'</a>'
        )
    return "\n        ".join(fragmenty)


def _buduj_wiersze_tabeli(serie: Sequence[SeriaDanych]) -> str:
    wiersze: List[str] = []
    for s in serie:
        min_data, min_val = s.minimum
        max_data, max_val = s.maksimum
        zmiana_kwota_txt, klasa_delta = formatuj_zmiane_bezwzgledna(s.zmiana_bezwzgledna, s.miejsca)
        zmiana_proc_txt, klasa_chg, czy_alert = formatuj_zmiane_procentowa(s.zmiana_procentowa)
        alert_html = '<span class="chg-alert">&gt;1%</span>' if czy_alert else ""

        wartosc_txt = formatuj_liczbe(s.ostatnia_wartosc, s.miejsca)
        kopiuj_val = format(s.ostatnia_wartosc, "f")
        kopiuj_label = f"{s.kod}: {wartosc_txt} {s.jednostka}"

        sort_kurs = f"{float(s.ostatnia_wartosc):.6f}"
        sort_delta = f"{float(s.zmiana_bezwzgledna):.6f}" if s.zmiana_bezwzgledna is not None else "0"
        sort_proc = f"{s.zmiana_procentowa:.6f}" if s.zmiana_procentowa is not None else "0"
        sort_srednia = f"{float(s.srednia):.6f}"
        pozycja = f"{s.pozycja_w_zakresie:.1f}"

        wiersze.append(
            f"<tr>"
            f'  <td>'
            f'    <div class="inst-cell">'
            f'      <span class="swatch" style="background:{html.escape(s.kolor)};"></span>'
            f'      <div>'
            f'        <span class="inst-code">{html.escape(s.kod)}</span>'
            f'        <span class="inst-name">{html.escape(s.nazwa)}</span>'
            f'      </div>'
            f'    </div>'
            f'  </td>'
            f'  <td class="mono">{html.escape(s.ostatnia_data.isoformat())}</td>'
            f'  <td class="num" data-sort-val="{sort_kurs}">'
            f'    <button type="button" class="copy-rate" data-copy-value="{html.escape(kopiuj_val)}" data-copy-label="{html.escape(kopiuj_label)}" title="Kliknij, aby skopiować">'
            f'      {html.escape(wartosc_txt)} <span class="ticker-unit">{html.escape(s.jednostka)}</span>'
            f'    </button>'
            f'  </td>'
            f'  <td class="num {klasa_delta}" data-sort-val="{sort_delta}">{html.escape(zmiana_kwota_txt)}</td>'
            f'  <td class="num" data-sort-val="{sort_proc}"><span class="chg {klasa_chg}">{html.escape(zmiana_proc_txt)}</span>{alert_html}</td>'
            f'  <td class="range-col">'
            f'    <div class="range-widget" title="Minimum: {html.escape(formatuj_liczbe(min_val, s.miejsca))} ({min_data.isoformat()}) · Maksimum: {html.escape(formatuj_liczbe(max_val, s.miejsca))} ({max_data.isoformat()})">'
            f'      <div class="range-track">'
            f'        <div class="range-fill" style="width:{pozycja}%; background:{html.escape(s.kolor)};"></div>'
            f'        <div class="range-marker" style="left:{pozycja}%; background:{html.escape(s.kolor)};"></div>'
            f'      </div>'
            f'      <div class="range-labels">'
            f'        <span>{html.escape(formatuj_liczbe(min_val, s.miejsca))}</span>'
            f'        <span>{html.escape(formatuj_liczbe(max_val, s.miejsca))}</span>'
            f'      </div>'
            f'    </div>'
            f'  </td>'
            f'  <td class="num" data-sort-val="{sort_srednia}">{html.escape(formatuj_liczbe(s.srednia, s.miejsca))}</td>'
            f'  <td class="num" data-sort-val="{s.liczba_notowan}">{s.liczba_notowan}</td>'
            f"</tr>"
        )
    return "\n              ".join(wiersze)


def _hash_pliku(sciezka: Path) -> str:
    """Krótki skrót SHA-256 pliku do unieważniania pamięci podręcznej przeglądarki (?v=...)."""
    return hashlib.sha256(sciezka.read_bytes()).hexdigest()[:8]


def _buduj_panel_wykresu_serii(seria: SeriaDanych, sciezka_rel: str, alt: str, lazy: bool = True) -> str:
    loading_attr = ' loading="lazy"' if lazy else ""
    zmiana_proc_txt, klasa_chg, _ = formatuj_zmiane_procentowa(seria.zmiana_procentowa)
    tytul = f"{seria.kod} — {seria.nazwa}"
    ostatni_txt = f"{formatuj_liczbe(seria.ostatnia_wartosc, seria.miejsca)} {seria.jednostka}"

    return (
        f'<article id="chart-{html.escape(seria.klucz)}" class="chart-panel" data-currency-card="{html.escape(seria.klucz)}">'
        f'  <div class="chart-panel-head">'
        f'    <div class="chart-panel-title">'
        f'      <span class="swatch" style="background:{html.escape(seria.kolor)};"></span>'
        f'      <h3>{html.escape(tytul)}</h3>'
        f'    </div>'
        f'    <div class="chart-panel-right">'
        f'      <span class="chart-stat">{html.escape(ostatni_txt)}</span>'
        f'      <span class="chg {klasa_chg}">{html.escape(zmiana_proc_txt)}</span>'
        f'    </div>'
        f'  </div>'
        f'  <div class="chart-panel-body">'
        f'    <button type="button" class="chart-trigger" data-zoom-src="{html.escape(sciezka_rel)}" data-zoom-title="{html.escape(tytul)}" aria-label="Powiększ wykres: {html.escape(tytul)}">'
        f'      <img class="chart-img" src="{html.escape(sciezka_rel)}" alt="{html.escape(alt)}"{loading_attr}>'
        f'    </button>'
        f'  </div>'
        f'</article>'
    )


def generuj_strone(
    katalog_danych: Path = KATALOG_DANYCH,
    katalog_wyjscia: Path = KATALOG_WYJSCIA_DOMYSLNY,
    katalog_szablonow: Path = KATALOG_SZABLONOW_DOMYSLNY,
    repo_url: str = DOMYSLNY_URL_REPO,
) -> int:
    """Generuje wykresy PNG oraz ``index.html``, ``style.css`` i ``app.js`` w ``katalog_wyjscia``.

    Zapisuje wyłącznie własne pliki (``index.html``, ``style.css``, ``app.js`` i ``wykresy/*.png``),
    nie usuwając innych plików istniejących w katalogu docelowym.
    """
    serie = wczytaj_serie(katalog_danych)
    if not serie:
        print(f"Błąd: brak poprawnych plików CSV w katalogu {katalog_danych}", file=sys.stderr)
        return 1

    waluty = [s for s in serie if not s.czy_zloto]
    zloto = next((s for s in serie if s.czy_zloto), None)

    katalog_wyjscia = Path(katalog_wyjscia)
    katalog_wykresow = katalog_wyjscia / "wykresy"
    katalog_wykresow.mkdir(parents=True, exist_ok=True)

    wykresy_glowne_html: List[str] = []
    if waluty:
        plik_waluty = katalog_wykresow / "waluty_wszystkie.png"
        rysuj_wykres_walut(waluty, plik_waluty)
        src_waluty = f"wykresy/waluty_wszystkie.png?v={_hash_pliku(plik_waluty)}"
        kody_walut = ", ".join(s.kod for s in waluty)
        wykresy_glowne_html.append(
            '<div class="overview-pane" data-overview-pane="levels">\n'
            '            <div class="overview-bar">\n'
            f'              <span class="overview-note">Średnie kursy NBP (Tabela A) w PLN · {html.escape(kody_walut)}</span>\n'
            f'              <button type="button" class="zoom-action" data-zoom-src="{src_waluty}" data-zoom-title="Kursy średnie walut NBP ({html.escape(kody_walut)})">Powiększ ⤢</button>\n'
            '            </div>\n'
            f'            <button type="button" class="chart-trigger" data-zoom-src="{src_waluty}" data-zoom-title="Kursy średnie walut NBP ({html.escape(kody_walut)})">\n'
            f'              <img class="chart-img" src="{src_waluty}" alt="Wykres średnich kursów walut NBP: {html.escape(kody_walut)}">\n'
            '            </button>\n'
            '          </div>'
        )

    plik_zmiany = katalog_wykresow / "zmiana_procentowa.png"
    rysuj_wykres_zmian_procentowych(serie, plik_zmiany)
    src_zmiany = f"wykresy/zmiana_procentowa.png?v={_hash_pliku(plik_zmiany)}"
    ukryj_procent = " hidden" if waluty else ""
    wykresy_glowne_html.append(
        f'<div class="overview-pane" data-overview-pane="percent"{ukryj_procent}>\n'
        '            <div class="overview-bar">\n'
        '              <span class="overview-note">Skumulowana zmiana procentowa od pierwszego notowania (0% = początek okresu)</span>\n'
        f'              <button type="button" class="zoom-action" data-zoom-src="{src_zmiany}" data-zoom-title="Zmiana procentowa od początku okresu (waluty i złoto)">Powiększ ⤢</button>\n'
        '            </div>\n'
        f'            <button type="button" class="chart-trigger" data-zoom-src="{src_zmiany}" data-zoom-title="Zmiana procentowa od początku okresu (waluty i złoto)">\n'
        f'              <img class="chart-img" src="{src_zmiany}" alt="Wykres zmiany procentowej kursów walut i złota NBP">\n'
        '            </button>\n'
        '          </div>'
    )

    sekcja_zlota_html = ""
    if zloto is not None:
        plik_zloto = katalog_wykresow / f"{zloto.klucz}.png"
        rysuj_wykres_pojedynczy(zloto, plik_zloto, szeroki=True)
        src_zloto = f"wykresy/{html.escape(zloto.klucz)}.png?v={_hash_pliku(plik_zloto)}"
        zmiana_z_txt, klasa_z, _ = formatuj_zmiane_procentowa(zloto.zmiana_procentowa)
        ostatnia_z = f"{formatuj_liczbe(zloto.ostatnia_wartosc, zloto.miejsca)} {zloto.jednostka}"
        sekcja_zlota_html = (
            '<section id="zloto" class="block" aria-labelledby="h-zloto">\n'
            f'      <article id="chart-{html.escape(zloto.klucz)}" class="panel">\n'
            '        <div class="panel-head">\n'
            '          <div>\n'
            f'            <h2 id="h-zloto">{html.escape(zloto.nazwa)}</h2>\n'
            f'            <p class="panel-sub">{zloto.pierwsza_data.isoformat()} – {zloto.ostatnia_data.isoformat()} · {zloto.liczba_notowan} sesji NBP</p>\n'
            '          </div>\n'
            '          <div class="chart-panel-right">\n'
            f'            <span class="chart-stat">{html.escape(ostatnia_z)}</span>\n'
            f'            <span class="chg {klasa_z}">{html.escape(zmiana_z_txt)}</span>\n'
            f'            <button type="button" class="zoom-action" data-zoom-src="{src_zloto}" data-zoom-title="{html.escape(zloto.nazwa)}">Powiększ ⤢</button>\n'
            '          </div>\n'
            '        </div>\n'
            '        <div class="panel-body">\n'
            f'          <button type="button" class="chart-trigger" data-zoom-src="{src_zloto}" data-zoom-title="{html.escape(zloto.nazwa)}">\n'
            f'            <img class="chart-img" src="{src_zloto}" alt="Wykres ceny 1 g złota NBP za cały okres" loading="lazy">\n'
            '          </button>\n'
            '        </div>\n'
            '      </article>\n'
            '    </section>'
        )

    przyciski_filtrow_html: List[str] = []
    wykresy_walut_html: List[str] = []
    for s in waluty:
        plik_waluty = katalog_wykresow / f"{s.klucz}.png"
        rysuj_wykres_pojedynczy(s, plik_waluty, szeroki=False)
        src_serii = f"wykresy/{s.klucz}.png?v={_hash_pliku(plik_waluty)}"
        przyciski_filtrow_html.append(
            f'<button type="button" class="tab" data-filter-currency="{html.escape(s.klucz)}" aria-pressed="false">'
            f"{html.escape(s.kod)}</button>"
        )
        wykresy_walut_html.append(
            _buduj_panel_wykresu_serii(
                s,
                src_serii,
                f"Wykres kursu średniego {s.kod} ({s.nazwa}) w PLN",
                lazy=True,
            )
        )

    katalog_szablonow = Path(katalog_szablonow)
    szablon = Template((katalog_szablonow / "index.html").read_text(encoding="utf-8"))
    css_hash = _hash_pliku(katalog_szablonow / "style.css") if (katalog_szablonow / "style.css").exists() else "1"
    js_hash = _hash_pliku(katalog_szablonow / "app.js") if (katalog_szablonow / "app.js").exists() else "1"

    najstarsza_data = min(s.pierwsza_data for s in serie)
    najnowsza_data = max(s.ostatnia_data for s in serie)

    tresc_html = szablon.substitute(
        repo_url=html.escape(repo_url.rstrip("/")),
        css_hash=css_hash,
        js_hash=js_hash,
        data_notowania=html.escape(najnowsza_data.isoformat()),
        zakres_danych=html.escape(f"{najstarsza_data.isoformat()} – {najnowsza_data.isoformat()}"),
        data_aktualizacji=html.escape(aktualny_czas_pl()),
        liczba_serii=html.escape(", ".join(s.kod for s in serie)),
        karty_kpi=_buduj_pasek_notowan(serie),
        wiersze_tabeli=_buduj_wiersze_tabeli(serie),
        wykresy_glowne="\n          ".join(wykresy_glowne_html),
        sekcja_zlota=sekcja_zlota_html,
        przyciski_filtrow="\n          ".join(przyciski_filtrow_html),
        wykresy_walut="\n        ".join(wykresy_walut_html),
    )

    (katalog_wyjscia / "index.html").write_text(tresc_html, encoding="utf-8")

    for nazwa_zasobu in ("style.css", "app.js"):
        zrodlo = katalog_szablonow / nazwa_zasobu
        if zrodlo.exists():
            cel = katalog_wyjscia / nazwa_zasobu
            if zrodlo.resolve() != cel.resolve():
                shutil.copyfile(zrodlo, cel)

    print(
        f"Wygenerowano stronę w {katalog_wyjscia}: "
        f"{len(serie)} serii (dane do {najnowsza_data.isoformat()}), "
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
