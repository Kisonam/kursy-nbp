# Odpowiedniki u dostawców i kosztorys

> Stan cen na **28 grudnia 2026 r.** (pierwsza wycena 22.11.2026; przy ponownych weryfikacjach 22–28.12.2026 żadna cena jednostkowa się nie zmieniła). Wszystkie kwoty w USD, **bez VAT** (kalkulatory dostawców nie doliczają podatków).
> Kosztorys AWS wykonano w oficjalnym kalkulatorze [AWS Pricing Calculator](https://calculator.aws/); ceny Azure i Google Cloud pochodzą z oficjalnych cenników tych dostawców (źródła na końcu).
>
> **Co działa dziś, a co jest planem (stan na 28.12.2026):**
> - **Dziś** dane aktualizuje tylko wstępny przepływ `kurs-eur.yml` (obok jest jeszcze `witaj.yml` — ręczna demonstracja z zajęć): pobiera wyłącznie kurs EUR (`curl` + `jq`, dopisanie wiersza do CSV), harmonogram w UTC. Nie ma jeszcze strony w GitHub Pages ani testów.
> - **Plan zespołu** (Uczestnik 2 — Tymofii Voloshaniuk): `pipeline.yml` z zadaniami `update_and_build` i `deploy`, `tests.yml`, alert jako *GitHub Issue*. Kolumny „GitHub” poniżej opisują tę **docelową** konfigurację.
> - **Poprawka przejściowa** (propozycja Uczestnika 4 — Anton Kolenchuk, `pobierz-kursy.yml`): jedno zadanie, które uruchamia istniejący skrypt `scripts/fetch_nbp.py` dla wszystkich 5 serii. Nie usuwa opóźnień GitHub Actions, ale je toleruje: każde uruchomienie pobiera okno ostatnich dni i scala dane po dacie, więc spóźnione lub pominięte uruchomienie nie zostawia braków ani duplikatów — do czasu, aż powstanie pełny `pipeline.yml`.
>
> **Wycena dotyczy potoku docelowego** (5 serii, strona z wykresami, alert). Dzisiejszy `kurs-eur.yml` wykonuje mniej pracy (1 zapytanie na uruchomienie, jeden plik, bez strony), więc jego odpowiednik w chmurze kosztowałby jeszcze mniej.

## 1. Założenia — ile pracy wykonuje potok docelowy

| Parametr | Wartość przyjęta do wyceny | Skąd ta liczba |
|---|---|---|
| Uruchomienia potoku | **30 / mies.** (22 uruchomienia planowe w dni robocze + uruchomienia ręczne, z zapasem) | `cron: '20 13 * * 1-5'` (13:20 czasu polskiego) + `workflow_dispatch` |
| Funkcje w jednym uruchomieniu | **2** — *pobierz kursy* i *generuj stronę* | dwa kroki potoku ETL; w `pipeline.yml` oba wykonuje zadanie `update_and_build`, a zadanie `deploy` (publikacja) odpowiada w AWS zwykłemu zapisowi plików do S3 |
| Zapytania do API NBP | ok. **110–150 / mies.** (5 serii × 22–30 uruchomień; `fetch_nbp.py` wysyła jedno zapytanie o zakres dat na serię) | EUR, USD, CHF, GBP + cena złota; API jest bezpłatne i nie wymaga klucza |
| Uzupełnienie historii (*backfill*) | **jednorazowo**, ok. 10 zapytań (6 miesięcy w paczkach po maks. 93 dni × 5 serii) | `scripts/backfill.py` — koszt pomijalny, niewliczany do kosztów miesięcznych |
| Czas i pamięć jednej funkcji | **10 s, 512 MB** (z dużym zapasem) | pobranie kilku kursów z API NBP + rysowanie wykresu (matplotlib) |
| Dane w pamięci obiektowej | **1 GB** (z ogromnym zapasem — realnie kilkaset KB) | pliki CSV + strona z wykresami |
| Zapisy (PUT) / odczyty (GET) | **1 000 / 10 000 mies.** | zapis CSV i plików strony; odczyty przez funkcje i CDN |
| Ruch na stronie | **10 000 odsłon / mies.**, ok. 300 KB i 4 żądania na odsłonę → **3 GB, 40 000 żądań** | strona z tabelą i wykresem PNG |

Celowo zawyżamy wszystkie wartości — jeśli wycena „z zapasem” wychodzi bliska zera, to rzeczywista będzie jeszcze niższa. Jednostki: w szacunku ruchu na stronie liczymy dziesiętnie (300 KB × 10 000 odsłon = 3 GB). AWS przelicza natomiast pamięć i transfer w jednostkach binarnych — np. 512 MB pamięci Lambda to 0,5 GB (stąd 300 GB-s, a nie 307,2), a bezpłatny limit CloudFront 1 TB to 1 024 GB (pkt 8).

## 2. Ile to kosztuje na GitHubie (nasze rozwiązanie)

| Usługa | Nasze użycie | Koszt |
|---|---|---|
| GitHub Actions — repozytorium **publiczne** (tak jak nasze) | ~30 uruchomień `pipeline.yml` (po 2 zadania) + `tests.yml` przy każdym `push` i *pull request* | **0 USD** — standardowe maszyny są bezpłatne dla repozytoriów publicznych |
| GitHub Actions — gdyby repozytorium było **prywatne** | każde zadanie zaokrąglane **w górę do pełnej minuty**: potok 30 × 2 zadania ≈ 60–90 min + testy ok. 50–70 przebiegów × 1 min → **ok. 110–160 min/mies.** | 0 USD — plan Free zawiera 12 USD użycia miesięcznie (≈ 2 000 min Linux), zużywamy ok. 5–8% |
| GitHub Pages | strona < 5 MB | **0 USD** (limity: strona do 1 GB, miękki limit 100 GB transferu/mies.) |

## 3. Odpowiedniki usług

| Element naszego potoku | GitHub (konfiguracja docelowa) | AWS | Microsoft Azure | Google Cloud |
|---|---|---|---|---|
| Harmonogram (zdarzenie czasowe) | `on: schedule` — `cron: '20 13 * * 1-5'` + `timezone: Europe/Warsaw` | **Amazon EventBridge Scheduler** — `cron(20 13 ? * MON-FRI *)` ze strefą `Europe/Warsaw` | **Timer trigger** w Azure Functions — na planie Flex Consumption (Linux) **tylko w UTC**¹: godzinę w cron trzeba zmieniać przy zmianie czasu letniego/zimowego | **Cloud Scheduler** (cron + strefa czasowa) |
| Uruchomienie ręczne | `workflow_dispatch` | wywołanie funkcji (konsola / `aws lambda invoke`) | wyzwalacz HTTP funkcji | `gcloud scheduler jobs run` |
| Obliczenia bez serwera | runner `ubuntu-latest` (nowa maszyna na każde zadanie) | **AWS Lambda** | **Azure Functions** (plan Flex Consumption) | **Cloud Run functions** (dawniej Cloud Functions) |
| Zbiór danych (CSV) | pliki `dane/*.csv` w repozytorium | **Amazon S3** (zasobnik) | **Azure Blob Storage** | **Cloud Storage** |
| Historia zmian danych | historia zatwierdzeń Git | wersjonowanie S3 (*S3 Versioning*) | wersjonowanie obiektów Blob | *Object Versioning* |
| Publikacja strony | GitHub Pages — zadanie `deploy` (`actions/deploy-pages`) | **S3 + Amazon CloudFront** (CDN); „wdrożenie” to zapis plików do S3 (wliczony w operacje PUT) | **Azure Static Web Apps** (plan Free)²; funkcja wdraża stronę przez token wdrożenia (SWA CLI). Najbliższy odpowiednik S3: statyczna witryna w Blob Storage (kontener `$web`) | **Firebase Hosting**; funkcja wdraża stronę przez *Firebase Hosting REST API* (konto usługi) |
| Uprawnienia potoku (najmniejsze, osobno dla każdego kroku) | `GITHUB_TOKEN` z `permissions` na poziomie zadań: `update_and_build` — `contents: write`, `issues: write`; `deploy` — `pages: write`, `id-token: write`; testy — `contents: read` | **osobna rola IAM dla każdej funkcji**: *pobierz kursy* — odczyt i zapis tylko w prefiksie `dane/`, `sns:Publish` i wywołanie funkcji *generuj stronę*; *generuj stronę* — odczyt `dane/`, zapis tylko w prefiksie `strona/` | osobna tożsamość zarządzana (*Managed Identity*) dla każdej funkcji + role RBAC ograniczone do jednego kontenera (*Storage Blob Data Contributor* / *Reader*) | osobne konto usługi (*service account*) dla każdej funkcji, z rolami tylko do jednego zasobnika |
| Testy automatyczne (CI) | `tests.yml` — `pytest` przy każdym `push` i *pull request*, na danych lokalnych | pozostają w GitHub Actions — testy dotyczą kodu, nie infrastruktury | jw. | jw. |
| Dzienniki | logi przebiegów Actions | Amazon CloudWatch Logs | Azure Monitor / Application Insights | Cloud Logging |
| Powiadomienie o zmianie kursu > 1% | GitHub Issue | Amazon SNS (e-mail) — funkcja wysyła wiadomość sama | Azure Monitor — **alert metryki** na własnej metryce funkcji (np. „liczba walut ze zmianą > 1%”) + grupa akcji (e-mail) | Cloud Monitoring — **alert oparty na logach** (wpis „ALERT” w logu funkcji) + kanał e-mail |
| Region najbliżej Polski | — | **Frankfurt** (`eu-central-1`); w Polsce brak regionu AWS — jest tylko *Local Zone* w Warszawie | **Poland Central** (Warszawa) | **europe-central2** (Warszawa) |

¹ Dokumentacja Azure Functions: ustawienia `WEBSITE_TIME_ZONE` i `TZ` nie są obsługiwane na Linuksie w planach Flex Consumption i Consumption. Na Linuksie strefę czasową obsługują dopiero droższe plany Premium i dedykowane (App Service). Na Windowsie `WEBSITE_TIME_ZONE` działa we wszystkich planach, ale aplikacje Python w Azure Functions działają na Linuksie, więc ta możliwość nas nie dotyczy.

² Static Web Apps przyjmuje pliki tylko przez wdrożenie (token wdrożenia, SWA CLI lub GitHub Action), a nie przez zwykły zapis do magazynu, jak S3. Dlatego w Azure prostszy technicznie byłby wariant „Blob Storage — statyczna witryna” (funkcja zapisuje pliki do kontenera `$web`). W wycenie zostawiamy Static Web Apps Free, bo ma bezpłatny transfer do 100 GB.

**Sekrety.** API NBP jest publiczne i nie wymaga klucza, więc do pobierania danych nie potrzeba żadnych sekretów. W AWS i Google Cloud uprawnienia nadają role (IAM, konta usług), bez kluczy w kodzie. Wyjątek to Azure: wdrożenie na Static Web Apps wymaga **tokenu wdrożenia** — to sekret, który przechowujemy w Azure Key Vault (funkcja odczytuje go przez tożsamość zarządzaną), nigdy w kodzie ani w repozytorium.

### Architektura odpowiednika w AWS

```mermaid
flowchart LR
    S["EventBridge Scheduler<br/>cron: dni robocze, Europe/Warsaw"] --> F1["Lambda: pobierz kursy"]
    F1 -->|"HTTPS GET"| NBP[("API NBP")]
    F1 -->|"zapis CSV<br/>(idempotentnie)"| B[("S3: dane/*.csv")]
    F1 -->|"wywołanie asynchroniczne<br/>(tylko gdy są nowe dane)"| F2["Lambda: generuj stronę"]
    B -->|"odczyt CSV"| F2
    F2 -->|"index.html + wykres PNG"| W[("S3: strona/")]
    W --> CF["CloudFront (CDN)"] --> U["Użytkownik"]
    F1 -.->|"logi"| CW["CloudWatch Logs"]
    F1 -.->|"zmiana kursu > 1%"| SNS["SNS: e-mail"]
```

### Jak zbudować ten potok w AWS — krok po kroku

1. **Zasobnik S3** w regionie `eu-central-1` z włączonym wersjonowaniem (odpowiednik historii Git) i blokadą dostępu publicznego (*Block Public Access*); dwa prefiksy: `dane/` (CSV) i `strona/` (pliki strony).
2. **Role IAM** — osobna dla każdej funkcji, z uprawnieniami tylko do „swojego” prefiksu (patrz tabela powyżej) i do zapisu własnych logów w CloudWatch Logs. Osobna rola dla EventBridge Scheduler pozwala tylko na `lambda:InvokeFunction` dla funkcji *pobierz kursy*.
3. **Lambda *pobierz kursy*** (Python) z logiką `scripts/fetch_nbp.py`. S3 nie pozwala dopisać wiersza do istniejącego pliku, dlatego funkcja — tak jak skrypt dziś — **pobiera cały CSV, scala go z nowymi notowaniami bez duplikatów i zapisuje z powrotem**; jeśli nic się nie zmieniło, niczego nie zapisuje (idempotentność).
4. **Lambda *generuj stronę*** — wywołuje ją asynchronicznie funkcja *pobierz kursy*, **raz na uruchomienie i tylko wtedy, gdy pojawiły się nowe dane**. Celowo nie używamy zdarzeń S3: każdy zapisany plik CSV (do 5 na uruchomienie) wywołałby funkcję osobno, a ponieważ funkcja zapisuje stronę do tego samego zasobnika, źle ustawiony filtr groziłby pętlą wywołań (przed tym ostrzega dokumentacja AWS). Biblioteka matplotlib nie jest w środowisku Lambda — dołączamy ją jako warstwę (*Lambda layer*) albo wdrażamy funkcję jako obraz kontenera.
5. **EventBridge Scheduler**: wyrażenie `cron(20 13 ? * MON-FRI *)`, strefa `Europe/Warsaw`, cel — Lambda *pobierz kursy*. Składnia różni się od GitHuba: sześć pól (z rokiem), a w dniu miesiąca lub tygodnia musi być `?`.
6. **CloudFront** z S3 jako źródłem i *Origin Access Control* — zasobnik pozostaje prywatny, stronę widać tylko przez CDN. Polityka zasobnika pozwala CloudFront czytać wyłącznie obiekty `strona/*` i tylko z tej jednej dystrybucji; w dystrybucji ustawiamy ścieżkę źródła `/strona` i domyślny obiekt `index.html`. Ponieważ `index.html` jest nadpisywany przy każdej aktualizacji, nadajemy mu krótki czas buforowania (np. `Cache-Control: max-age=300`) albo po zapisie zlecamy unieważnienie (*invalidation*) — pierwsze 1 000 ścieżek miesięcznie jest bezpłatne. Inaczej CDN mógłby pokazywać starą stronę aż do wygaśnięcia pamięci podręcznej.
7. **Sprzątanie** (w odwrotnej kolejności): harmonogram → wyłączenie i usunięcie dystrybucji CloudFront → funkcje Lambda i ich grupy logów → temat SNS z subskrypcją e-mail → opróżnienie zasobnika (**wszystkie wersje obiektów**) i jego usunięcie → role IAM.

## 4. Kosztorys AWS z kalkulatora (region Frankfurt, ceny bez bezpłatnych limitów)

W kalkulatorze wybrano wariant **bez bezpłatnego limitu** (*Without Free Tier*), żeby pokazać rzeczywiste ceny jednostkowe. Wpływ bezpłatnych limitów opisuje punkt 5.

| Usługa | Konfiguracja w kalkulatorze | Obliczenie | Koszt / mies. (kalkulator) |
|---|---|---|---|
| AWS Lambda | 60 wywołań × 10 000 ms × 512 MB, x86 | 300 GB-s × 0,0000166667 + 60 × 0,0000002 = 0,005 | **0,01 USD** |
| Amazon S3 Standard | 1 GB, 1 000 PUT, 10 000 GET | 1 GB × 0,0245 + 1 000 × 0,0000054 + 10 000 × 0,00000043 = 0,034 | **0,03 USD** |
| Amazon EventBridge Scheduler | 30 wywołań | w cenniku AWS pierwsze 14 mln wywołań miesięcznie kosztuje **0 USD** (stały próg cenowy, niezależny od okresu Free Tier); 1,15 USD/mln płaci się dopiero powyżej 14 mln | **0,00 USD** |
| Amazon CloudFront (Europa) | 3 GB transferu, 40 000 żądań HTTPS | transfer 3 GB × 0,085 = 0,255 → **0,26**; żądania 40 000 × 0,0000012 = 0,048 → **0,05** | **0,31 USD** |
| **Razem** | | | **0,35 USD / mies. · 4,20 USD / rok**³ |

³ Kalkulator zaokrągla do pełnych centów **każdą pozycję cząstkową** (np. osobno transfer i żądania CloudFront), a dopiero potem je sumuje — stąd 0,31 zamiast 0,303 dla CloudFront i 0,35 USD razem. Bez zaokrągleń: 0,005 + 0,0342 + 0 + 0,303 = **0,3422 USD/mies.** (4,11 USD/rok).

![Podsumowanie kosztorysu w AWS Pricing Calculator](img/aws-kalkulator-podsumowanie.jpg)

![Usługi w kosztorysie AWS](img/aws-kalkulator-uslugi.jpg)

Kolumna *Config Summary* w kalkulatorze nie pokazuje pamięci ani czasu działania funkcji Lambda, dlatego dołączamy szczegóły obliczeń z edycji usług: Lambda (512 MB pamięci, 60 × 10 000 ms → 300 GB-s; pole *ephemeral storage* to osobny, bezpłatny do 512 MB dysk tymczasowy) oraz CloudFront (zaokrąglenie każdej pozycji osobno: 0,26 + 0,05 = 0,31 USD).

![Lambda — pamięć, czas działania i obliczenia w kalkulatorze](img/aws-kalkulator-lambda.jpg)

![CloudFront — transfer, żądania i obliczenia w kalkulatorze](img/aws-kalkulator-cloudfront.jpg)

Zrzuty ekranu pochodzą z udostępnionego kosztorysu (data kosztorysu: 28.12.2026 — ponowne przeliczenie po cenach z tego dnia dało te same kwoty co 22.12.2026). Link (tylko do odczytu, ważny 1 rok): https://calculator.aws/#/estimate?id=703c3372b8597071607d8b825a4254d5b98e4392

**Wniosek:** w wariancie AWS prawie cały koszt (0,31 z 0,35 USD) to **dostarczanie strony użytkownikom** (transfer CDN), a nie przetwarzanie danych. Obliczenia kosztują ok. 0,005 USD miesięcznie — to typowa cecha przetwarzania bezserwerowego: płaci się za faktyczny czas wykonania, a gdy funkcja nie działa, koszt wynosi zero.

## 5. Bezpłatne limity (Free Tier) — dlaczego realnie płacimy ok. 0,03 USD

| Usługa | Bezpłatny limit miesięczny | Nasze użycie | Koszt z limitem |
|---|---|---|---|
| AWS Lambda | 1 mln wywołań + 400 000 GB-s — **zawsze bezpłatne**, także dla nowych kont | 60 wywołań, 300 GB-s (0,075% limitu) | 0 USD |
| EventBridge Scheduler | 14 mln wywołań — stały próg 0 USD w cenniku (AWS opisuje go też jako część Free Tier) | 30 | 0 USD |
| CloudFront (pay-as-you-go) | 1 TB transferu + 10 mln żądań — zawsze bezpłatne | 3 GB, 40 000 żądań | 0 USD |
| CloudWatch Logs | 5 GB danych dzienników | kilka MB | 0 USD |
| Amazon S3 | **brak** stałego bezpłatnego limitu — nowe konta dostają kredyty (100 USD + do 100 USD za wykonanie zadań startowych) na plan Free trwający do 6 miesięcy | 1 GB | ok. 0,03 USD — w planie Free pokrywane z kredytów (z własnej kieszeni 0 USD); po przejściu na plan płatny ok. 0,03 USD |
| **Razem** | | | **ok. 0,03 USD / mies.** (w planie Free: 0 USD z własnej kieszeni) |

Uwagi:
- Według FAQ AWS większość nowych klientów **nie musi podawać karty płatniczej** przy rejestracji (w niektórych przypadkach AWS może o nią poprosić w celu weryfikacji tożsamości). Po zakończeniu planu Free (6 miesięcy lub wyczerpanie kredytów) konto trzeba przełączyć na plan płatny — inaczej zostanie zamknięte (90 dni na decyzję).
- CloudFront ma też **plany ze stałą opłatą miesięczną** (*flat-rate*), w tym plan **Free za 0 USD** (100 GB transferu, 1 mln żądań, bez opłat za przekroczenie). Według dokumentacji nie jest on jednak dostępny dla kont korzystających z AWS Free Tier — dlatego w kosztorysie użyto modelu *pay-as-you-go*. Na koncie płatnym plan Free byłby dobrą opcją dla naszego ruchu.

## 6. Azure i Google Cloud — ta sama praca, ceny z cenników

### Microsoft Azure (region Poland Central)

| Usługa | Obliczenie | Bez limitu | Z bezpłatnym limitem |
|---|---|---|---|
| Azure Functions, Flex Consumption | 300 GB-s × 0,000037 + 60 × 0,40 USD/mln | 0,011 USD | 0 USD (limit: 100 000 GB-s + 250 000 wykonań na subskrypcję) |
| Blob Storage, Hot LRS | 1 GB × 0,0196 + 1 000 zapisów (0,054 / 10 000) + 10 000 odczytów (0,0043 / 10 000) | 0,029 USD | 0,029 USD |
| Static Web Apps, plan Free⁴ | strona < 5 MB, 3 GB transferu | 0 USD | 0 USD (limit 100 GB transferu/mies.) |
| Azure Monitor — alert metryki | 1 monitorowany szereg czasowy; pierwsze 10 kosztuje 0 USD (próg cennika), potem 0,10 USD/mies. | 0 USD | 0 USD |
| **Razem** | | **ok. 0,04 USD** | **ok. 0,03 USD** |

⁴ Static Web Apps Free to osobny, bezpłatny **plan usługi** (nie czasowy limit Free Tier), dlatego ma 0 USD w obu kolumnach. Nie można w nim przekroczyć 100 GB transferu — powyżej trzeba przejść na plan Standard: **9 USD/mies. za aplikację** plus 0,20 USD/GB nadwyżki ponad 100 GB.

Azure Functions wymagają konta magazynu dla samego środowiska funkcji (`AzureWebJobsStorage` — m.in. blokady wyzwalacza czasowego). Używamy tego samego konta, co dla plików CSV; dodatkowe operacje to ułamki centa miesięcznie.

Blob Storage nie figuruje na aktualnej liście bezpłatnych usług konta Azure (ani „zawsze bezpłatnych”, ani „12 miesięcy”), dlatego jego koszt pozostaje także w kolumnie z limitami.

Uwaga: w regionie Poland Central obliczenia w planie Flex są droższe niż w West Europe (0,000037 wobec 0,000026 USD za GB-s). Przy naszej skali to różnica rzędu 0,003 USD. Klasyczny plan Consumption (tańszy i z większym limitem) jest oznaczony jako przestarzały, a jego wersja dla systemu Linux zostanie wycofana **30 września 2028 r.** — dlatego wybieramy plan Flex, akceptując harmonogram w UTC (przypis ¹).

### Google Cloud (region europe-central2, Warszawa)

| Usługa | Obliczenie | Bez limitu | Z bezpłatnym limitem |
|---|---|---|---|
| Cloud Run functions (1 vCPU, 512 MiB) | 600 vCPU-s × 0,0000336 + 300 GiB-s × 0,0000035 + 60 × 0,40 USD/mln | 0,021 USD | 0 USD (limit: 180 000 vCPU-s, 360 000 GiB-s, 2 mln żądań) |
| Cloud Scheduler | 1 zadanie × 0,10 USD | 0,10 USD | 0 USD (3 zadania bezpłatnie na konto rozliczeniowe) |
| Cloud Storage Standard | 1 GiB × ok. 0,023 + 1 000 operacji klasy A (0,005 / 1 000) + 10 000 klasy B (0,0004 / 1 000) | 0,032 USD | 0,032 USD — bezpłatny limit obowiązuje **tylko w 3 regionach w USA**, nie w Warszawie |
| Firebase Hosting, plan Blaze⁵ | 3 GB transferu × 0,15 USD/GB | 0,45 USD | 0 USD (bezpłatnie 360 MB/dzień i 10 GB danych; nasze ok. 100 MB/dzień) |
| Cloud Monitoring — alert oparty na logach | 1 warunek | 0 USD⁶ | 0 USD⁶ |
| **Razem** | | **ok. 0,60 USD** | **ok. 0,03 USD** |

⁵ Cloud Run functions wymagają projektu z włączonym rozliczaniem, a funkcje w Firebase — planu **Blaze** (płatność za użycie). W planie Blaze Hosting zachowuje ten sam bezpłatny limit co w bezpłatnym planie Spark; płaci się dopiero za nadwyżkę (0,15 USD/GB transferu).

⁶ Według cennika Cloud Monitoring opłata za zasady alertów (0,35 USD/mies. za warunek) ma obowiązywać **nie wcześniej niż od 1 września 2027 r.**; od tego momentu koszt Google Cloud może wzrosnąć o ok. 0,35 USD/mies. w obu kolumnach (przy jednym warunku alertu).

Uwaga: bezpłatny limit Cloud Run jest naliczany jako rabat kwotowy według cen regionów *Tier 1* (np. us-central1). Warszawa należy do droższego *Tier 2*, więc limit wyrażony w sekundach jest w praktyce nieco mniejszy — przy naszym zużyciu (0,3% limitu) nie ma to znaczenia.

## 7. Porównanie i wybór

| | GitHub (nasze rozwiązanie) | AWS | Azure | Google Cloud |
|---|---|---|---|---|
| Koszt bez bezpłatnych limitów | — | 0,35 USD | 0,04 USD⁷ | 0,60 USD |
| Koszt z bezpłatnymi limitami | **0 USD** | ok. 0,03 USD | ok. 0,03 USD | ok. 0,03 USD (najwcześniej od 09.2027 ok. 0,38 USD)⁶ |
| Harmonogram w strefie `Europe/Warsaw` | tak | tak | nie na planie Flex (UTC) | tak |
| Punktualność harmonogramu | **niegwarantowana**⁸ | uruchomienie o zadanej porze | uruchomienie o zadanej porze | uruchomienie o zadanej porze |
| Region w Polsce | — | nie (Frankfurt) | tak | tak |
| Karta płatnicza przy rejestracji | nie | **nie** (większość nowych klientów) | konto Free: **tak**; *Azure for Students*: **nie** (100 USD na 12 mies.) | **tak** (okres próbny 300 USD / 90 dni) |

⁷ Azure jest tańszy w kolumnie „bez limitów” tylko dlatego, że hosting strony to bezpłatny plan Static Web Apps (przypis ⁴). W AWS i Google Cloud za transfer strony płaci się według cennika (CloudFront 0,085 USD/GB, Firebase 0,15 USD/GB).

⁸ GitHub uruchamia zadania `schedule` z opóźnieniem zależnym od obciążenia. W naszym repozytorium wszystkie 39 zaplanowanych uruchomień `kurs-eur.yml` (2.11–28.12.2026) wystartowało z opóźnieniem od 2,7 do 22,6 godz. (mediana 8,6 godz.) względem 12:20 UTC — to właśnie spowodowało brak kursu EUR z 1.12.2026. Dlatego potok musi pobierać okno kilku dni, a nie tylko „najnowszy” kurs.

Wnioski:
1. **Przy naszej skali wybór dostawcy nie zależy od ceny** — z bezpłatnymi limitami każdy kosztuje ok. 3 centy miesięcznie. Rozstrzygają: zgodność z zasadą kursu „bez karty płatniczej” (AWS lub *Azure for Students*), obecność regionu w Polsce (Azure, Google Cloud), obsługa strefy czasowej w harmonogramie i znajomość narzędzi w zespole.
2. **GitHub Actions + Pages pozostaje najlepszym wyborem dla tego projektu:** 0 USD, brak konta u dostawcy chmury, a dane i ich historia są w tym samym repozytorium co kod. Jedyny istotny argument za chmurą to **punktualność harmonogramu** (przypis ⁸) — przy kursach publikowanych raz dziennie kilkugodzinne opóźnienie nie szkodzi, jeśli potok pobiera okno kilku dni.
3. W wariantach AWS i Google Cloud o koszcie decyduje **transfer strony do użytkowników, nie obliczenia** — w AWS to prawie 90% kosztu (0,31 z 0,35 USD).

## 8. Co, jeśli skala wzrośnie? (AWS, ceny z kalkulatora)

| Scenariusz | Transfer / żądania CDN | Koszt bez limitów | Koszt z limitem CloudFront (1 TB = 1 024 GB, 10 mln żądań)⁹ |
|---|---|---|---|
| Nasz projekt: 10 000 odsłon / mies. | 3 GB / 40 tys. | 0,35 USD | ok. 0,03 USD |
| Popularna strona: 1 mln odsłon | 300 GB / 4 mln | ok. 30 USD (300 × 0,085 + 4 mln × 0,0000012 = 30,30) | ok. 0,03 USD — nadal w limicie |
| Bardzo popularna: 10 mln odsłon | 3 000 GB / 40 mln | ok. 303 USD (255 + 48) | ok. 204 USD (1 976 GB × 0,085 + 30 mln × 0,0000012 = 167,96 + 36) |
| Potok co godzinę zamiast w dni robocze | bez zmian | Lambda: ok. 0,06 USD zamiast 0,01 (730 uruchomień *pobierz kursy* × 5 GB-s; *generuj stronę* tylko przy nowych danych); górna granica, gdyby obie funkcje działały zawsze: 0,12 USD | 0 USD (nadal w limicie Lambda) |

⁹ AWS rozlicza transfer w jednostkach binarnych (1 TB = 1 024 GB), dlatego bezpłatny limit to 1 024 GB.

Uruchamianie potoku co godzinę (ok. 24 razy częściej) praktycznie nie zmienia rachunku — NBP publikuje kursy raz dziennie, więc dzięki idempotentności liczba zapisów do S3 się nie zwiększa, a rośnie tylko czas pracy funkcji pobierającej. Przy bezpłatnym limicie CloudFront rachunek pozostaje na poziomie ok. 0,03 USD aż do ok. 2,5 mln odsłon miesięcznie (wtedy 4 żądania na odsłonę wyczerpują limit 10 mln żądań); rośnie dopiero przy milionach odsłon.

## 9. Czego nie wliczono i na co uważać

- **Podatek VAT** (23% w Polsce) — kalkulatory podają ceny netto.
- **Amazon SNS** (powiadomienie o zmianie kursu > 1%) — przy jednym zbiorczym e-mailu dziennie najwyżej ok. 22 e-maile miesięcznie (w notatniku analitycznym — stan danych z 28.12.2026, okres 22.05–20.11.2026 — próg 1% przekroczono w 55 dniach, a bez złota w 9); bezpłatnie co miesiąc jest 1 000 e-maili i 1 mln żądań API, a bez limitu koszt wyniósłby < 0,001 USD, dlatego pominięto go w kalkulatorze.
- **Testy (CI)** pozostają w GitHub Actions także w wariancie chmurowym — w publicznym repozytorium bezpłatnie.
- **Starsze wersje obiektów S3** — przy wersjonowaniu każda zmiana CSV zostawia poprzednią wersję. Przy plikach rzędu kilku KB to koszt pomijalny; w większej skali warto dodać regułę cyklu życia (*lifecycle*), która usuwa wersje starsze niż np. 90 dni.
- **Własna domena** (np. Amazon Route 53 + rejestracja domeny) — opcjonalna, niewliczona.
- **Dzienniki CloudWatch** powyżej 5 GB (logi Lambda są rozliczane jako dzienniki usług AWS — *vended logs*; we Frankfurcie 0,63 USD/GB w klasie Standard i 0,285 USD/GB w klasie Infrequent Access, dla pierwszych 10 TB) — przy kilku MB miesięcznie nie dotyczy, ale nadmiarowe logowanie w pętli potrafi to zmienić.
- **Ochrona przed niespodziewanym rachunkiem:** w prawdziwej chmurze należy ustawić **budżet z alertem** (np. AWS Budgets, 1 USD/mies.), bo — w przeciwieństwie do GitHub Free i planu Free AWS — konto płatne nie zatrzymuje usług po przekroczeniu kwoty.
- Ceny są zmienne; przed wdrożeniem należy powtórzyć wycenę w kalkulatorze.

## Źródła (dostęp 22.11.2026, ponowna weryfikacja 22–28.12.2026)

- AWS Pricing Calculator — kosztorys „Potok danych NBP (kursy walut) – odpowiednik AWS”, region Europe (Frankfurt): https://calculator.aws/#/estimate?id=703c3372b8597071607d8b825a4254d5b98e4392
- AWS Free Tier — plany i kredyty: https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier-plans.html · FAQ: https://aws.amazon.com/free/free-tier-faqs/
- AWS Lambda: https://aws.amazon.com/lambda/pricing/ · zdarzenia S3 (ostrzeżenie o pętli): https://docs.aws.amazon.com/lambda/latest/dg/with-s3.html
- EventBridge: https://aws.amazon.com/eventbridge/pricing/ · składnia harmonogramu: https://docs.aws.amazon.com/scheduler/latest/UserGuide/schedule-types.html · S3: https://aws.amazon.com/s3/pricing/
- CloudFront: https://aws.amazon.com/cloudfront/pricing/ · plany *flat-rate*: https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/flat-rate-pricing-plan.html · *Origin Access Control*: https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-restricting-access-to-s3.html
- CloudWatch: https://aws.amazon.com/cloudwatch/pricing/ · SNS: https://aws.amazon.com/sns/pricing/ · Regiony AWS: https://docs.aws.amazon.com/global-infrastructure/latest/regions/aws-regions.html
- Azure Functions: https://azure.microsoft.com/en-us/pricing/details/functions/ · plan Flex: https://learn.microsoft.com/en-us/azure/azure-functions/flex-consumption-plan · wyzwalacz czasowy i strefa czasowa: https://learn.microsoft.com/en-us/azure/azure-functions/functions-bindings-timer
- Azure Blob Storage — ceny z Azure Retail Prices API (https://prices.azure.com), region Poland Central
- Azure Static Web Apps — limity: https://learn.microsoft.com/en-us/azure/static-web-apps/quotas · cennik: https://azure.microsoft.com/en-us/pricing/details/app-service/static/
- Azure Monitor (alerty) — ceny z Azure Retail Prices API, region Poland Central · cennik: https://azure.microsoft.com/en-us/pricing/details/monitor/
- Azure for Students: https://azure.microsoft.com/en-us/free/students · konto Azure: https://azure.microsoft.com/en-us/pricing/purchase-options/azure-account
- Cloud Run: https://cloud.google.com/run/pricing · Cloud Scheduler: https://cloud.google.com/scheduler/pricing · Cloud Storage: https://cloud.google.com/storage/pricing
- Google Cloud — bezpłatne limity i okres próbny: https://docs.cloud.google.com/free/docs/free-cloud-features · Firebase (plany Spark i Blaze): https://firebase.google.com/pricing · Firebase Hosting REST API: https://firebase.google.com/docs/hosting/api-deploy
- Cloud Monitoring (alerty): https://cloud.google.com/monitoring/pricing
- GitHub Actions — rozliczenia: https://docs.github.com/en/billing/concepts/product-billing/github-actions · ceny maszyn i zaokrąglanie minut: https://docs.github.com/en/billing/reference/actions-runner-pricing · `schedule` i `timezone`: https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax · GitHub Pages — limity: https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits
