from datetime import date
from decimal import Decimal
from io import BytesIO
from urllib.error import HTTPError, URLError

import pytest

import fetch_nbp as nbp


def test_nowa_data_dodaje_wiersz(tmp_path):
    plik = tmp_path / "eur.csv"
    plik.write_text("data,kurs\n2026-10-29,4.3951\n", encoding="utf-8")
    nowe = {date(2026, 10, 30): Decimal("4.3955")}

    wynik = nbp.scal_i_zapisz(plik, nowe, nbp.NAGLOWEK_WALUTY)

    assert wynik == (1, 0, True)
    assert plik.read_text(encoding="utf-8").splitlines() == [
        "data,kurs",
        "2026-10-29,4.3951",
        "2026-10-30,4.3955",
    ]


def test_ponowny_zapis_nie_tworzy_duplikatu(tmp_path):
    plik = tmp_path / "eur.csv"
    kursy = {date(2026, 10, 30): Decimal("4.3955")}
    nbp.scal_i_zapisz(plik, kursy, nbp.NAGLOWEK_WALUTY)
    przed = plik.read_bytes()

    wynik = nbp.scal_i_zapisz(plik, kursy, nbp.NAGLOWEK_WALUTY)

    assert wynik == (0, 0, False)
    assert plik.read_bytes() == przed


def test_korekta_zastepuje_kurs_z_tej_samej_daty(tmp_path):
    plik = tmp_path / "eur.csv"
    plik.write_text("data,kurs\n2026-10-30,4.3900\n", encoding="utf-8")
    korekta = {date(2026, 10, 30): Decimal("4.3955")}

    wynik = nbp.scal_i_zapisz(plik, korekta, nbp.NAGLOWEK_WALUTY)

    assert wynik == (0, 1, True)
    assert plik.read_text(encoding="utf-8") == "data,kurs\n2026-10-30,4.3955\n"


def test_porzadkuje_stare_duplikaty(tmp_path):
    plik = tmp_path / "eur.csv"
    plik.write_text("data,kurs\n" + "2026-12-23,4.4388\n" * 3, encoding="utf-8")

    nbp.scal_i_zapisz(plik, {}, nbp.NAGLOWEK_WALUTY)

    assert plik.read_text(encoding="utf-8") == "data,kurs\n2026-12-23,4.4388\n"


def test_brak_tabeli_nie_dopisuje_kursu_w_sobote(tmp_path, monkeypatch):
    def brak_danych(request, timeout):
        raise HTTPError(request.full_url, 404, "Not Found", {}, BytesIO(b"Brak danych"))

    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.setattr(nbp.urllib.request, "urlopen", brak_danych)
    plik = tmp_path / "eur.csv"
    piatek = "data,kurs\n2026-10-23,4.3917\n"
    plik.write_text(piatek, encoding="utf-8")
    sobota = date(2026, 10, 24)

    kod = nbp.aktualizuj(["eur"], sobota, sobota, tmp_path, scisle=True)

    assert kod == 0
    assert plik.read_text(encoding="utf-8") == piatek


@pytest.mark.parametrize("scisle, oczekiwany_kod", [(False, 0), (True, 1)])
def test_awaria_sieci_po_wyczerpaniu_prob(tmp_path, monkeypatch, scisle, oczekiwany_kod):
    def awaria(request, timeout):
        raise URLError("timeout")

    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.setattr(nbp.urllib.request, "urlopen", awaria)
    monkeypatch.setattr(nbp.time, "sleep", lambda sekundy: None)
    dzien = date(2026, 10, 23)

    kod = nbp.aktualizuj(["eur"], dzien, dzien, tmp_path, scisle=scisle)

    assert kod == oczekiwany_kod
    assert not (tmp_path / "eur.csv").exists()


def test_kursy_pomijaja_bledne_daty_i_wartosci():
    odpowiedz = {
        "code": "EUR",
        "rates": [
            {"effectiveDate": "2026-10-30", "mid": "4.3955"},
            {"effectiveDate": "2026-02-30", "mid": "4.0"},
            {"effectiveDate": "2026-10-29", "mid": -1},
            {"effectiveDate": "2026-10-28", "mid": "abc"},
            {"effectiveDate": "2026-10-27"},
        ],
    }

    assert nbp.przetworz_kursy(odpowiedz, "eur") == {date(2026, 10, 30): Decimal("4.3955")}


def test_zloto_pomija_bledne_daty_i_wartosci():
    odpowiedz = [
        {"data": "2026-11-20", "cena": "481.23"},
        {"data": "2026-11-19", "cena": 0},
        {"data": "2026-11-18", "cena": "NaN"},
        {"data": "2026-11-31", "cena": 500},
    ]

    assert nbp.przetworz_zloto(odpowiedz) == {date(2026, 11, 20): Decimal("481.23")}


def test_94_dni_dzielone_bez_luk_i_nakladania():
    zakresy = nbp.zakresy_dat(date(2026, 1, 1), date(2026, 4, 4))

    assert list(zakresy) == [
        (date(2026, 1, 1), date(2026, 4, 3)),
        (date(2026, 4, 4), date(2026, 4, 4)),
    ]
