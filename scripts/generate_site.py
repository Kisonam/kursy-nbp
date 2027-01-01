#!/usr/bin/env python3
"""Generator statycznej strony HTML i wykresów PNG z kursami NBP dla GitHub Pages.

Wczytuje pliki CSV z katalogu ``dane/`` (utworzone przez ``scripts/fetch_nbp.py``
i ``scripts/backfill.py``), generuje wykresy za cały okres przy użyciu ``matplotlib``
oraz buduje stronę ``index.html`` z tabelą ostatnich kursów, dzienną zmianą (%)
i datą aktualizacji.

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

METADANE_INSTRUMENTOW: Dict[str, Tuple[str, str, str, int, str]] = {
    # klucz: (kod, nazwa polska, jednostka, miejsca po przecinku, kolor hex)
    "eur": ("EUR", "Euro", "PLN", 4, "#1d4ed8"),
    "usd": ("USD", "Dolar amerykański", "PLN", 4, "#059669"),
    "chf": ("CHF", "Frank szwajcarski", "PLN", 4, "#7c3aed"),
    "gbp": ("GBP", "Funt szterling", "PLN", 4, "#dc2626"),
    "czk": ("CZK", "Korona czeska", "PLN", 4, "#0891b2"),
    "jpy": ("JPY", "Jen japoński", "PLN", 4, "#db2777"),
    "nok": ("NOK", "Korona norweska", "PLN", 4, "#4f46e5"),
    "sek": ("SEK", "Korona szwedzka", "PLN", 4, "#0d9488"),
    ZLOTO: ("ZŁOTO", "Złoto (1 g, próba 1000)", "PLN / g", 2, "#b45309"),
}

KOLORY_ZAPASOWE: Tuple[str, ...] = ("#0284c7", "#16a34a", "#9333ea", "#ea580c", "#0f766e")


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
    """Formatuje liczbę po polsku (przecinek dziesiętny, spacja jako separator tysięcy)."""
    tekst = f"{wartosc:,.{miejsca}f}"
    return tekst.replace(",", " ").replace(".", ",")


def formatuj_zmiane_bezwzgledna(zmiana: Optional[Decimal], miejsca: int, jednostka: str) -> Tuple[str, str]:
    """Zwraca ``(tekst, klasa_css)`` dla dziennej zmiany kwotowej."""
    if zmiana is None:
        return "—", "delta-flat"
    if zmiana > 0:
        znak, klasa = "+", "delta-up"
    elif zmiana < 0:
        znak, klasa = "-", "delta-down"
    else:
        znak, klasa = "", "delta-flat"
    kwota = formatuj_liczbe(abs(zmiana), miejsca)
    return f"{znak}{kwota} {jednostka}", klasa


def formatuj_zmiane_procentowa(zmiana_proc: Optional[float]) -> Tuple[str, str, bool]:
    """Zwraca ``(etykieta, klasa_pill, czy_alert)`` dla dziennej zmiany procentowej."""
    if zmiana_proc is None:
        return "—", "pill-flat", False
    czy_alert = abs(zmiana_proc) > PROG_ALERTU_PROC
    if abs(zmiana_proc) < 0.005:
        return "0,00%", "pill-flat", False
    liczba = f"{abs(zmiana_proc):.2f}".replace(".", ",")
    if zmiana_proc > 0:
        return f"▲ +{liczba}%", "pill-up", czy_alert
    return f"▼ -{liczba}%", "pill-down", czy_alert


# --------------------------------------------------------------------------- wykresy (matplotlib)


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


def _stylizuj_os(ax, mdates, mticker, etykieta_y: str, format_y: str) -> None:
    ax.set_facecolor("#ffffff")
    ax.grid(True, which="major", linestyle="--", linewidth=0.75, color="#e2e8f0", alpha=0.95)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#cbd5e1")
    ax.spines["bottom"].set_color("#cbd5e1")
    ax.tick_params(colors="#475569", labelsize=9.2)
    ax.set_ylabel(etykieta_y, fontsize=9.8, color="#334155", fontweight="bold", labelpad=8)
    ax.xaxis.set_major_locator(mdates.AutoDateLocator(minticks=4, maxticks=8))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d.%m.%Y"))
    ax.yaxis.set_major_formatter(mticker.FormatStrFormatter(format_y))


def rysuj_wykres_walut(waluty: Sequence[SeriaDanych], sciezka: Path) -> None:
    """Zbiorczy wykres średnich kursów wszystkich walut za cały okres."""
    plt, mdates, mticker = _importuj_matplotlib()
    fig, ax = plt.subplots(figsize=(10.5, 4.5), dpi=150)
    fig.patch.set_facecolor("#ffffff")

    for seria in waluty:
        y = [float(w) for w in seria.wartosci]
        etykieta = f"{seria.kod}: {formatuj_liczbe(seria.ostatnia_wartosc, seria.miejsca)} PLN"
        ax.plot(seria.daty, y, color=seria.kolor, linewidth=2.0, label=etykieta, zorder=4)
        ax.scatter([seria.ostatnia_data], [y[-1]], color=seria.kolor, s=30, zorder=5)

    _stylizuj_os(ax, mdates, mticker, "Kurs średni [PLN]", "%.2f")
    ymin, ymax = ax.get_ylim()
    rozstep = (ymax - ymin) or 0.1
    ax.set_ylim(ymin - rozstep * 0.08, ymax + rozstep * 0.24)
    ax.set_title(
        "Średnie kursy walut NBP (Tabela A) — cały okres",
        fontsize=12,
        fontweight="bold",
        color="#0f172a",
        pad=12,
    )
    ax.legend(
        loc="upper left",
        frameon=True,
        facecolor="#ffffff",
        edgecolor="#e2e8f0",
        ncol=min(4, max(1, len(waluty))),
        fontsize=9.2,
    )
    fig.autofmt_xdate(rotation=25, ha="right")
    fig.tight_layout()
    fig.savefig(sciezka, dpi=150, bbox_inches="tight", facecolor="#ffffff")
    plt.close(fig)


def rysuj_wykres_zmian_procentowych(serie: Sequence[SeriaDanych], sciezka: Path) -> None:
    """Wykres względnej zmiany procentowej (początek okresu = 0%) dla walut i złota."""
    plt, mdates, mticker = _importuj_matplotlib()
    fig, ax = plt.subplots(figsize=(10.5, 4.5), dpi=150)
    fig.patch.set_facecolor("#ffffff")

    ax.axhline(0.0, color="#94a3b8", linestyle=":", linewidth=1.2, zorder=2)

    for seria in serie:
        baza = float(seria.wartosci[0])
        if baza == 0:
            continue
        zmiany = [(float(w) / baza - 1.0) * 100.0 for w in seria.wartosci]
        ostatnia_zmiana = f"{zmiany[-1]:+.1f}%".replace(".", ",")
        styl_linii = "--" if seria.czy_zloto else "-"
        ax.plot(
            seria.daty,
            zmiany,
            color=seria.kolor,
            linewidth=2.1 if seria.czy_zloto else 1.9,
            linestyle=styl_linii,
            label=f"{seria.kod} ({ostatnia_zmiana})",
            zorder=4,
        )
        ax.scatter([seria.ostatnia_data], [zmiany[-1]], color=seria.kolor, s=28, zorder=5)

    _stylizuj_os(ax, mdates, mticker, "Zmiana od początku okresu [%]", "%+.1f%%")
    ymin, ymax = ax.get_ylim()
    rozstep = (ymax - ymin) or 1.0
    ax.set_ylim(ymin - rozstep * 0.08, ymax + rozstep * 0.24)
    ax.set_title(
        "Zmiana procentowa od pierwszego notowania (waluty i złoto)",
        fontsize=12,
        fontweight="bold",
        color="#0f172a",
        pad=12,
    )
    ax.legend(
        loc="upper left",
        frameon=True,
        facecolor="#ffffff",
        edgecolor="#e2e8f0",
        ncol=min(5, max(1, len(serie))),
        fontsize=9.0,
    )
    fig.autofmt_xdate(rotation=25, ha="right")
    fig.tight_layout()
    fig.savefig(sciezka, dpi=150, bbox_inches="tight", facecolor="#ffffff")
    plt.close(fig)


def rysuj_wykres_pojedynczy(seria: SeriaDanych, sciezka: Path, szeroki: bool = False) -> None:
    """Szczegółowy wykres jednej serii ze średnią, minimum, maksimum i ostatnim punktem."""
    plt, mdates, mticker = _importuj_matplotlib()
    rozmiar = (10.5, 4.1) if szeroki else (6.8, 3.8)
    fig, ax = plt.subplots(figsize=rozmiar, dpi=150)
    fig.patch.set_facecolor("#ffffff")

    y = [float(w) for w in seria.wartosci]
    ymin_val = min(y)
    ymax_val = max(y)
    rozstep = (ymax_val - ymin_val) or (abs(ymax_val) * 0.05) or 0.1
    y_dol = ymin_val - rozstep * 0.16
    y_gora = ymax_val + rozstep * 0.28

    ax.plot(seria.daty, y, color=seria.kolor, linewidth=2.1, zorder=4)
    ax.fill_between(seria.daty, y, y_dol, color=seria.kolor, alpha=0.10, zorder=2)

    srednia_f = float(seria.srednia)
    ax.axhline(
        srednia_f,
        color="#64748b",
        linestyle="--",
        linewidth=1.1,
        alpha=0.9,
        zorder=3,
        label=f"Średnia: {formatuj_liczbe(seria.srednia, seria.miejsca)} {seria.jednostka}",
    )

    min_data, min_val = seria.minimum
    max_data, max_val = seria.maksimum
    ax.scatter(
        [min_data],
        [float(min_val)],
        color="#be123c",
        s=36,
        zorder=6,
        label=f"Min: {formatuj_liczbe(min_val, seria.miejsca)} ({min_data.isoformat()})",
    )
    ax.scatter(
        [max_data],
        [float(max_val)],
        color="#047857",
        s=36,
        zorder=6,
        label=f"Max: {formatuj_liczbe(max_val, seria.miejsca)} ({max_data.isoformat()})",
    )
    ax.scatter(
        [seria.ostatnia_data],
        [float(seria.ostatnia_wartosc)],
        color=seria.kolor,
        edgecolor="#ffffff",
        linewidth=1.4,
        s=54,
        zorder=7,
        label=f"Ostatni: {formatuj_liczbe(seria.ostatnia_wartosc, seria.miejsca)} ({seria.ostatnia_data.isoformat()})",
    )

    if seria.miejsca <= 2:
        format_y = f"%.{seria.miejsca}f"
    else:
        format_y = "%.3f" if rozstep < 0.15 else "%.2f"
    etykieta_y = f"Cena [{seria.jednostka}]" if seria.czy_zloto else f"Kurs [{seria.jednostka}]"
    _stylizuj_os(ax, mdates, mticker, etykieta_y, format_y)
    ax.set_ylim(y_dol, y_gora)
    ax.set_title(
        f"{seria.nazwa} ({seria.kod})",
        fontsize=11.8,
        fontweight="bold",
        color="#0f172a",
        pad=11,
    )
    ax.legend(
        loc="upper left",
        frameon=True,
        facecolor="#ffffff",
        edgecolor="#e2e8f0",
        fontsize=8.3,
        ncol=2,
    )
    fig.autofmt_xdate(rotation=25, ha="right")
    fig.tight_layout()
    fig.savefig(sciezka, dpi=150, bbox_inches="tight", facecolor="#ffffff")
    plt.close(fig)


# --------------------------------------------------------------------------- generowanie HTML


def _buduj_karty_kpi(serie: Sequence[SeriaDanych]) -> str:
    fragmenty: List[str] = []
    for s in serie:
        wartosc_txt = html.escape(formatuj_liczbe(s.ostatnia_wartosc, s.miejsca))
        zmiana_proc_txt, klasa_pill, czy_alert = formatuj_zmiane_procentowa(s.zmiana_procentowa)
        alert_html = '<span class="pill pill-alert" title="Zmiana dzienna przekroczyła 1%">&gt;1%</span>' if czy_alert else ""
        klasa_karty = "kpi-card is-gold" if s.czy_zloto else "kpi-card"
        styl_ramki = f' style="border-top-color: {html.escape(s.kolor)};"'
        fragmenty.append(
            f'<article class="{klasa_karty}"{styl_ramki}>'
            f'  <div class="kpi-head">'
            f'    <span class="kpi-code">{html.escape(s.kod)}</span>'
            f'    <span class="kpi-name">{html.escape(s.nazwa)}</span>'
            f'  </div>'
            f'  <div class="kpi-value">{wartosc_txt}<span class="kpi-unit">{html.escape(s.jednostka)}</span></div>'
            f'  <div class="kpi-footer">'
            f'    <div><span class="pill {klasa_pill}">{html.escape(zmiana_proc_txt)}</span>{alert_html}</div>'
            f'    <span class="kpi-date">{html.escape(s.ostatnia_data.isoformat())}</span>'
            f'  </div>'
            f'</article>'
        )
    return "\n        ".join(fragmenty)


def _buduj_wiersze_tabeli(serie: Sequence[SeriaDanych]) -> str:
    wiersze: List[str] = []
    for s in serie:
        min_data, min_val = s.minimum
        max_data, max_val = s.maksimum
        zmiana_kwota_txt, klasa_delta = formatuj_zmiane_bezwzgledna(s.zmiana_bezwzgledna, s.miejsca, s.jednostka)
        zmiana_proc_txt, klasa_pill, czy_alert = formatuj_zmiane_procentowa(s.zmiana_procentowa)
        alert_html = '<span class="pill pill-alert">&gt;1%</span>' if czy_alert else ""
        klasa_wiersza = ' class="row-gold"' if s.czy_zloto else ""

        wiersze.append(
            f"<tr{klasa_wiersza}>"
            f'  <td>'
            f'    <div class="instrument-cell">'
            f'      <span class="color-dot" style="background:{html.escape(s.kolor)};"></span>'
            f'      <div>'
            f'        <span class="instrument-code">{html.escape(s.kod)}</span>'
            f'        <span class="instrument-name">{html.escape(s.nazwa)}</span>'
            f'      </div>'
            f'    </div>'
            f'  </td>'
            f'  <td>{html.escape(s.ostatnia_data.isoformat())}</td>'
            f'  <td class="num val-strong">{html.escape(formatuj_liczbe(s.ostatnia_wartosc, s.miejsca))} {html.escape(s.jednostka)}</td>'
            f'  <td class="num {klasa_delta}">{html.escape(zmiana_kwota_txt)}</td>'
            f'  <td class="num"><span class="pill {klasa_pill}">{html.escape(zmiana_proc_txt)}</span>{alert_html}</td>'
            f'  <td class="num">{html.escape(formatuj_liczbe(min_val, s.miejsca))}<span class="sub-date">{html.escape(min_data.isoformat())}</span></td>'
            f'  <td class="num">{html.escape(formatuj_liczbe(max_val, s.miejsca))}<span class="sub-date">{html.escape(max_data.isoformat())}</span></td>'
            f'  <td class="num">{html.escape(formatuj_liczbe(s.srednia, s.miejsca))}</td>'
            f'  <td class="num">{s.liczba_notowan}</td>'
            f"</tr>"
        )
    return "\n              ".join(wiersze)


def _karta_wykresu(tytul: str, opis_meta: str, sciezka_rel: str, alt: str, lazy: bool = False) -> str:
    loading_attr = ' loading="lazy"' if lazy else ""
    return (
        f'<article class="card chart-card">'
        f'  <div class="chart-card-head">'
        f'    <h3>{html.escape(tytul)}</h3>'
        f'    <span class="chart-meta">{html.escape(opis_meta)}</span>'
        f'  </div>'
        f'  <img class="chart-img" src="{html.escape(sciezka_rel)}" alt="{html.escape(alt)}"{loading_attr}>'
        f'</article>'
    )


def generuj_strone(
    katalog_danych: Path = KATALOG_DANYCH,
    katalog_wyjscia: Path = KATALOG_WYJSCIA_DOMYSLNY,
    katalog_szablonow: Path = KATALOG_SZABLONOW_DOMYSLNY,
    repo_url: str = DOMYSLNY_URL_REPO,
) -> int:
    """Generuje wykresy PNG oraz ``index.html`` + ``style.css`` w ``katalog_wyjscia``.

    Zapisuje wyłącznie własne pliki (``index.html``, ``style.css`` i ``wykresy/*.png``),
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
        kody_walut = ", ".join(s.kod for s in waluty)
        wykresy_glowne_html.append(
            _karta_wykresu(
                f"Kursy średnie walut ({kody_walut})",
                "Wartości w PLN",
                "wykresy/waluty_wszystkie.png",
                f"Wykres średnich kursów walut NBP: {kody_walut}",
            )
        )

    plik_zmiany = katalog_wykresow / "zmiana_procentowa.png"
    rysuj_wykres_zmian_procentowych(serie, plik_zmiany)
    wykresy_glowne_html.append(
        _karta_wykresu(
            "Zmiana procentowa od początku okresu",
            "Skala względna (pierwsze notowanie = 0%)",
            "wykresy/zmiana_procentowa.png",
            "Wykres zmiany procentowej kursów walut i złota NBP od początku okresu",
        )
    )

    sekcja_zlota_html = ""
    if zloto is not None:
        plik_zloto = katalog_wykresow / f"{zloto.klucz}.png"
        rysuj_wykres_pojedynczy(zloto, plik_zloto, szeroki=True)
        karta_zlota = _karta_wykresu(
            f"{zloto.nazwa}",
            f"{zloto.pierwsza_data.isoformat()} – {zloto.ostatnia_data.isoformat()} · {zloto.liczba_notowan} notowań",
            f"wykresy/{zloto.klucz}.png",
            "Wykres ceny 1 g złota NBP za cały okres",
            lazy=True,
        )
        sekcja_zlota_html = (
            '<section class="section" aria-labelledby="sec-zloto">\n'
            '      <div class="section-head">\n'
            '        <h2 id="sec-zloto">Notowania ceny złota NBP</h2>\n'
            '        <p class="section-desc">Osobna skala dla ceny 1&nbsp;g złota (próby 1000) w PLN publikowanej przez NBP.</p>\n'
            '      </div>\n'
            f'      {karta_zlota}\n'
            '    </section>'
        )

    wykresy_walut_html: List[str] = []
    for s in waluty:
        plik_waluty = katalog_wykresow / f"{s.klucz}.png"
        rysuj_wykres_pojedynczy(s, plik_waluty, szeroki=False)
        wykresy_walut_html.append(
            _karta_wykresu(
                f"{s.kod} — {s.nazwa}",
                f"{s.pierwsza_data.isoformat()} – {s.ostatnia_data.isoformat()} · {s.liczba_notowan} notowań",
                f"wykresy/{s.klucz}.png",
                f"Wykres kursu średniego {s.kod} ({s.nazwa}) w PLN",
                lazy=True,
            )
        )

    szablon_html_sciezka = Path(katalog_szablonow) / "index.html"
    styl_css_sciezka = Path(katalog_szablonow) / "style.css"
    szablon = Template(szablon_html_sciezka.read_text(encoding="utf-8"))

    najstarsza_data = min(s.pierwsza_data for s in serie)
    najnowsza_data = max(s.ostatnia_data for s in serie)

    tresc_html = szablon.substitute(
        repo_url=html.escape(repo_url.rstrip("/")),
        data_notowania=html.escape(najnowsza_data.isoformat()),
        zakres_danych=html.escape(f"{najstarsza_data.isoformat()} – {najnowsza_data.isoformat()}"),
        data_aktualizacji=html.escape(aktualny_czas_pl()),
        liczba_serii=html.escape(", ".join(s.kod for s in serie)),
        karty_kpi=_buduj_karty_kpi(serie),
        wiersze_tabeli=_buduj_wiersze_tabeli(serie),
        wykresy_glowne="\n        ".join(wykresy_glowne_html),
        sekcja_zlota=sekcja_zlota_html,
        wykresy_walut="\n        ".join(wykresy_walut_html),
    )

    (katalog_wyjscia / "index.html").write_text(tresc_html, encoding="utf-8")
    docelowy_css = katalog_wyjscia / "style.css"
    if styl_css_sciezka.resolve() != docelowy_css.resolve():
        shutil.copyfile(styl_css_sciezka, docelowy_css)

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
        help="katalog z plikami index.html i style.css (domyślnie: %(default)s)",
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
