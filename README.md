# Bezserwerowy potok danych: kursy walut NBP

[![Pobierz kursy NBP](https://github.com/Kisonam/kursy-nbp/actions/workflows/pipeline.yml/badge.svg)](https://github.com/Kisonam/kursy-nbp/actions/workflows/pipeline.yml)
[![Tests](https://github.com/Kisonam/kursy-nbp/actions/workflows/tests.yml/badge.svg)](https://github.com/Kisonam/kursy-nbp/actions/workflows/tests.yml)
[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/Kisonam/kursy-nbp/blob/main/notebooks/analiza_kursow.ipynb)

Automatyczny, bezserwerowy (*serverless*) potok danych ETL działający w całości w chmurze GitHub (bez własnego serwera i bez karty płatniczej). W każdy dzień roboczy pobiera średnie kursy walut obcych oraz cenę złota z publicznego interfejsu **Narodowego Banku Polskiego (API NBP)**, idempotentnie zapisuje je w plikach CSV, generuje wykresy i publikuje aktualną stronę WWW na **GitHub Pages**.

- **Strona projektu (GitHub Pages):** <https://kisonam.github.io/kursy-nbp/>
- **Pełny kosztorys chmurowy (AWS, Azure, GCP):** [`docs/kosztorys.md`](docs/kosztorys.md)
- **Notatnik analityczny (Google Colab):** [`notebooks/analiza_kursow.ipynb`](notebooks/analiza_kursow.ipynb)

---

## Cel projektu

Zbudowanie niezawodnego, powtarzalnego i w pełni zautomatyzowanego potoku danych:
1. **Extract** — pobieranie średnich kursów 4 walut z tabeli A NBP (**EUR, USD, CHF, GBP**) oraz ceny 1 g złota próby 1000 (`/api/cenyzlota`) z obsługą ponowień i dni wolnych (`404 Brak danych`).
2. **Transform & Load** — walidacja danych (`Decimal`, poprawne daty, wartości dodatnie) oraz idempotentne scalanie z plikami `dane/*.csv` (bez duplikatów i pustych zatwierdzeń).
3. **Wizualizacja i publikacja** — automatyczne generowanie wykresów PNG (`matplotlib`) i statycznej strony HTML (`index.html`) wdrażanej na GitHub Pages jako artefakt.
4. **Jakość i analityka** — testy jednostkowe (`pytest`) przy każdym `push` i *pull request*, analiza statystyczna i korelacje w Google Colab oraz porównanie odpowiedników i kosztów w AWS, Microsoft Azure i Google Cloud.

---

## Skład zespołu i podział pracy

| Rola | Uczestnik | Zakres odpowiedzialności | Główne pliki |
|---|---|---|---|
| **Uczestnik 1** | Artem Radovskyi (`Kisonam`) | Zbiór danych, backfill historii (6 mies.) i skrypty ETL | `scripts/fetch_nbp.py`, `scripts/backfill.py`, `dane/*.csv` |
| **Uczestnik 2** | Tymofii Voloshaniuk (`tvoloshaniuk`) | GitHub Actions, testy jednostkowe (`pytest`), bezpieczeństwo CI/CD | `.github/workflows/pipeline.yml`, `.github/workflows/tests.yml`, `tests/`, `.gitignore`, `pytest.ini` |
| **Uczestnik 3** | Volodymyr Cherevatyi (`MAHAON26`) | Wizualizacja (`matplotlib`), strona WWW i publikacja na GitHub Pages | `scripts/generate_site.py`, `templates/index.html`, `templates/style.css`, etap `deploy` w `pipeline.yml` |
| **Uczestnik 4** | Anton Kolenchuk | Odpowiedniki u dostawców chmurowych, kosztorys (AWS Calculator, Azure, GCP) i analiza w Colab | `docs/kosztorys.md`, `docs/img/*`, `notebooks/analiza_kursow.ipynb` |
| **Uczestnik 5** | Kyrylo Pliasun | Architektura, dokumentacja projektu i prezentacja końcowa | `README.md`, materiały prezentacji |

---

## Architektura

```mermaid
flowchart LR
    T["Harmonogram (cron 13:20 pon.–pt.)<br/>lub uruchomienie ręczne"] --> J1["GitHub Actions: pobierz"]
    J1 -->|"HTTPS GET (okno 10 dni)"| NBP[("API NBP<br/>Tabela A + złoto")]
    NBP -->|"JSON"| E["scripts/fetch_nbp.py<br/>Extract + Transform + Load"]
    E -->|"idempotentny zapis"| CSV[("dane/*.csv<br/>EUR, USD, CHF, GBP, złoto")]
    CSV -->|"odczyt danych"| G["scripts/generate_site.py<br/>+ templates/"]
    G -->|"wykresy PNG + index.html"| ART["Artefakt GitHub Pages<br/>(_site/)"]
    ART --> J2["GitHub Actions: deploy<br/>(actions/deploy-pages)"]
    J2 --> PAGES["GitHub Pages"]
    PAGES --> U["Użytkownik w przeglądarce"]

    CSV -.->|"surowe CSV przez HTTPS"| COLAB["Google Colab<br/>notebooks/analiza_kursow.ipynb"]
    PUSH["push / pull_request"] --> CI["GitHub Actions: tests.yml<br/>pytest (tests/)"]
```

---

## Struktura repozytorium

```text
.
├── .github/workflows/
│   ├── pipeline.yml          # Główny potok: pobranie danych, zapis CSV, generowanie strony i deploy na Pages
│   ├── tests.yml             # Testy automatyczne pytest przy każdym push i pull request
│   └── witaj.yml             # Wstępny przepływ testowy z etapu 0
├── dane/
│   ├── eur.csv               # Średni kurs EUR (Tabela A NBP)
│   ├── usd.csv               # Średni kurs USD (Tabela A NBP)
│   ├── chf.csv               # Średni kurs CHF (Tabela A NBP)
│   ├── gbp.csv               # Średni kurs GBP (Tabela A NBP)
│   └── zloto.csv             # Cena 1 g złota próby 1000 w PLN
├── scripts/
│   ├── fetch_nbp.py          # Skrypt ETL (tylko biblioteka standardowa Pythona)
│   ├── backfill.py           # Jednorazowe uzupełnienie historii wstecz (domyślnie 6 miesięcy)
│   └── generate_site.py      # Generator wykresów PNG (matplotlib) i strony HTML
├── templates/
│   ├── index.html            # Szablon strony głównej (tabela kursów, zmiana %, wykresy)
│   └── style.css             # Style CSS strony
├── tests/
│   ├── test_fetch_nbp.py     # Testy idempotentności, walidacji, obsługi 404 i podziału zakresów
│   └── test_backfill.py      # Testy wyznaczania dat dla backfillu
├── docs/
│   ├── kosztorys.md          # Szczegółowe porównanie AWS, Azure, GCP i wycena z kalkulatora AWS
│   └── img/                  # Zrzuty ekranu z AWS Pricing Calculator
├── notebooks/
│   └── analiza_kursow.ipynb  # Notatnik Google Colab: statystyki, zmienność, korelacje walut i złota
├── pytest.ini                # Konfiguracja pytest (pythonpath = scripts)
├── .gitignore                # Wykluczenia środowisk lokalnych i plików tymczasowych
└── README.md
```

---

## Harmonogram i wybór czasu uruchomienia (UTC vs `Europe/Warsaw`)

Narodowy Bank Polski publikuje tabelę A kursów średnich w dni robocze zazwyczaj między **11:45 a 12:15 czasu polskiego**. Uruchomienie potoku o **13:20 czasu warszawskiego** daje ponad godzinę zapasu na publikację tabeli:

- w czystym czasie **UTC** odpowiada to:
  - **zimą (CET, UTC+1):** `20 12 * * 1-5` (12:20 UTC),
  - **latem (CEST, UTC+2):** `20 11 * * 1-5` (11:20 UTC).
- W `.github/workflows/pipeline.yml` zastosowano obsługę strefy czasowej w GitHub Actions:
  ```yaml
  schedule:
    - cron: '20 13 * * 1-5'
      timezone: 'Europe/Warsaw'
  ```
  Dzięki temu harmonogram automatycznie uwzględnia zmianę czasu zimowego i letniego przez cały rok.

**Odporność na opóźnienia i dni wolne:**
- Zdarzenia `schedule` w GitHub Actions mogą startować z opóźnieniem zależnym od obciążenia infrastruktury GitHub.
- Dlatego `fetch_nbp.py` nie pobiera wyłącznie „dzisiejszej” daty, lecz **okno ostatnich 10 dni kalendarzowych** (`--dni 10`) i idempotentnie scala je po dacie — ewentualna luka z pominiętego dnia samoczynnie uzupełni się przy kolejnym uruchomieniu bez tworzenia duplikatów.
- W weekendy i święta API NBP zwraca `HTTP 404 Brak danych`, co skrypt traktuje jako normalny brak nowej tabeli (kod wyjścia `0`, brak zmian w repozytorium).

---

## Jak uruchomić (krok po kroku)

### 1. Uruchomienie w chmurze (na własnym forku GitHub)

1. Kliknij **Fork**, aby utworzyć własną kopię repozytorium.
2. W swoim repozytorium przejdź do **Settings → Pages → Build and deployment → Source** i wybierz **GitHub Actions**.
3. Przejdź do karty **Actions** i włącz przepływy pracy (*Enable workflows*).
4. Wybierz **Pobierz kursy NBP → Run workflow**:
   - przy pierwszym uruchomieniu możesz podać np. `dni = 90`, aby uzupełnić ewentualne zaległości z ostatnich 90 dni (domyślnie `10`).
5. Po zakończeniu zadań `pobierz` i `deploy` kliknij link wygenerowany w kroku **Wdróż na GitHub Pages** — strona będzie dostępna pod adresem `https://<twoja-nazwa>.github.io/kursy-nbp/`.

### 2. Uruchomienie lokalne (Python >= 3.9)

```bash
# 1. Pobranie ostatnich 10 dni dla EUR, USD, CHF, GBP i złota (nie wymaga dodatkowych pakietów)
python scripts/fetch_nbp.py

# 2. Jednorazowe uzupełnienie historii za ostatnie 6 miesięcy
python scripts/backfill.py --miesiace 6

# 3. Wygenerowanie wykresów PNG i strony HTML do folderu _site/
python -m pip install matplotlib
python scripts/generate_site.py --wyjscie _site

# 4. Uruchomienie testów jednostkowych
python -m pip install pytest
python -m pytest -q
```

Wygenerowaną stronę można otworzyć lokalnie w przeglądarce: `_site/index.html`.

---

## Analiza danych w Google Colab

Notatnik [`notebooks/analiza_kursow.ipynb`](notebooks/analiza_kursow.ipynb) wczytuje pliki `dane/*.csv` bezpośrednio z repozytorium GitHub (bez ręcznego pobierania) i wyznacza:
- statystyki opisowe (średnia, mediana, minimum, maksimum, rozstęp),
- zmienność dzienną i dni z przekroczeniem progu zmiany > 1%,
- macierz korelacji pomiędzy walutami i ceną złota,
- kontrolę jakości danych (wykrywanie luk i duplikatów).

---

## Odpowiedniki u dostawców i kosztorys

Pełna analiza architektury chmurowej, założeń, limitów *Free Tier* oraz zrzuty ekranu z oficjalnego kalkulatora **AWS Pricing Calculator** znajdują się w osobnym dokumencie: **[`docs/kosztorys.md`](docs/kosztorys.md)**.

### Podsumowanie kosztów miesięcznych (założenia: ~30 uruchomień/mies., 5 serii, 10 000 odsłon strony/mies.)

| Platforma | Główne usługi | Koszt bez Free Tier | Koszt z Free Tier |
|---|---|---:|---:|
| **GitHub (nasze rozwiązanie)** | GitHub Actions + repozytorium Git + GitHub Pages | — | **0,00 USD** |
| **AWS** (`eu-central-1`, Frankfurt) | EventBridge Scheduler + Lambda + S3 + CloudFront + SNS | 0,35 USD | **ok. 0,03 USD** |
| **Microsoft Azure** (`Poland Central`) | Azure Functions (Flex) + Blob Storage + Static Web Apps Free | 0,04 USD | **ok. 0,03 USD** |
| **Google Cloud** (`europe-central2`) | Cloud Scheduler + Cloud Run functions + Cloud Storage + Firebase Hosting | 0,60 USD | **ok. 0,03 USD** |

**Główny wniosek:** przy naszej skali obliczenia bezserwerowe mieszczą się głęboko w bezpłatnych limitach u wszystkich dostawców, a głównym kosztem w chmurze komercyjnej byłby transfer strony (CDN) i magazyn obiektowy. GitHub Actions + GitHub Pages zapewnia pełną funkcjonalność za **0 USD** i bez podawania karty płatniczej.

---

## Bezpieczeństwo

- **Brak sekretów w repozytorium:** interfejs API NBP (`https://api.nbp.pl`) jest publiczny i nie wymaga kluczy API ani haseł. Repozytorium nie zawiera żadnych tokenów ani danych wrażliwych.
- **Zasada najmniejszych uprawnień (`permissions`):**
  - poziom globalny `pipeline.yml`: `contents: read`;
  - zadanie `pobierz`: wyłącznie `contents: write` (zapis nowych danych CSV);
  - zadanie `deploy`: wyłącznie `pages: write` oraz `id-token: write` (publikacja artefaktu Pages, bez prawa zapisu do repozytorium);
  - `tests.yml`: wyłącznie `contents: read`.
- **Integralność danych i współbieżność:**
  - `fetch_nbp.py` waliduje każdą datę i wartość (`Decimal`, wyłącznie liczby dodatnie) oraz zapisuje pliki atomowo (plik tymczasowy + `os.replace`);
  - sekcja `concurrency` (`group: dane-nbp`, `cancel-in-progress: false`) zapobiega równoczesnym konfliktom zapisu CSV i wdrożeń Pages;
  - `.gitignore` blokuje przypadkowe dodanie `.env`, `.venv/` i plików cache.

---

## Sprzątanie zasobów

Projekt nie utrzymuje żadnych płatnych ani stale działających maszyn wirtualnych — każde uruchomienie GitHub Actions po zakończeniu zwalnia przydzielonego runnera. Aby całkowicie wyłączyć potok:

1. **Wyłączenie harmonogramu:** karta **Actions → Pobierz kursy NBP → menu `⋯` → Disable workflow** (zatrzymuje automatyczne uruchamianie w dni robocze).
2. **Wyłączenie strony WWW:** **Settings → Pages → Build and deployment** → wyłącz publikację (*Unpublish site*).
3. **Usunięcie repozytorium (opcjonalnie):** **Settings → General → Danger Zone → Delete this repository**.
4. **Uwaga dla wariantu AWS/Azure/GCP:** kolejność usuwania zasobów chmurowych (harmonogram → CDN → funkcje i logi → powiadomienia → opróżnienie wszystkich wersji w S3 → role IAM) opisano w [`docs/kosztorys.md`](docs/kosztorys.md).
