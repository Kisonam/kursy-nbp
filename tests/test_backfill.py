from datetime import date

import pytest

from backfill import miesiace_wstecz


@pytest.mark.parametrize("rok, ostatni_dzien_lutego", [(2026, 28), (2024, 29)])
def test_trzy_miesiace_przed_koncem_maja(rok, ostatni_dzien_lutego):
    poczatek = miesiace_wstecz(date(rok, 5, 31), 3)

    assert poczatek == date(rok, 2, ostatni_dzien_lutego)
