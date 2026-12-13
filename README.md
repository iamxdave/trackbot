# trackbot

Badawczy bot tradingowy (Binance, krypto) i laboratorium strategii: dane w czasie rzeczywistym, algorytm ewolucyjny,
backtesty bez patrzenia w przyszłość oraz **protokół testów ustalany przed zobaczeniem wyników** (dane odłożone,
walk-forward, limit prób). Oprócz krypto porównuje ETF na indeksy, ETF z dźwignią i wybór pojedynczych spółek.

> **To nie jest porada inwestycyjna.** Wyniki historyczne nie gwarantują przyszłych. Bot nie wysyła prawdziwych zleceń
> na futures. Najpierw testy na niby, potem testnet, a na końcu małe kwoty.

## Najważniejsze wyniki

Pełne tabele, reguły i zastrzeżenia: [docs/09_PROTOKOL_TESTOW.md](docs/09_PROTOKOL_TESTOW.md). Kwoty w USD, po kosztach,
bez podatków.

### 1. Bot krótkoterminowy (świece 1m, spot) – brak przewagi

Na 3 latach danych (BTC, ETH, SOL) wszystkie boty tracą na danych niewidzianych przy nauce (−1,6% do −3%).
Nawet bez prowizji przewaga była bliska zeru (+0,2%). Pozycje zamknięte w ciągu 60 minut przegrywały w ok. 96–98% przypadków.

### 2. Bot trendowy long/short (futures, świece 4h) – przeszedł wszystkie kryteria (próba 1 z 3)

Kandydat: wejście po wybiciu ponad maksimum z ok. 10 dni, filtr trendu EMA i „czystości” ruchu, trailing stop, ryzyko 1%.

| Test | Wynik |
|---|---|
| Walk-forward 2023–2024 (4 półrocza) | +20,4%, profit factor 1,69, 3/4 półroczy na plus |
| Dane odłożone 2025–2026, BTC/ETH/SOL | **+5,3%**, maks. spadek 8,2% (kupno i trzymanie: −36% do −63%) |
| 7 monet nieużytych w nauce, 2021–2026 | średnio **+55%**, 5/7 na plus |
| 10 kolejnych świeżych monet | średnio +18%, 6/10 na plus |
| Statystyka (bootstrap 567 transakcji) | P(średnia ≤ 0) = 0,002 |
| Koszty ×2 / parametry ±20% | +4,2% / 30 z 30 wariantów na plus |

Niezależny drugi backtest dał te same transakcje, a bot na żywo podejmuje decyzje identyczne z backtestem
(test automatyczny). Zysk w słabym rynku jest skromny i opiera się na kilku dużych trendach (ok. 31% wygranych).

### 3. Większe ryzyko, wysoki % wygranych, funding

| Wariant | Wynik |
|---|---|
| Ryzyko 8% na transakcję (dane odłożone 2025–26) | +9,5% przy spadku 25,9%: ryzyko ×8 dało zysk ×1,8 |
| Ryzyko 5% + dźwignia do 3×, 17 monet 2021–26 | +21% rocznie, ale w latach 2023–26 tylko +7,5% rocznie |
| Ryzyko 12% | w latach 2023–26 strata (−4,5% rocznie), spadek kapitału do 58% |
| Strategia „powrót do średniej” | **64% wygranych, a mimo to strata** (−1,5%) |
| Funding (pozycja bez ryzyka ceny) | 71–87% dodatnich rozliczeń; 2021: +36% rocznie, 2025–26: ok. +2–3% |
| Bot 1–2% + odsetki 4% od wolnej gotówki | ok. +9–11% rocznie w latach 2021–26, żaden rok na minusie |

### 4. ETF na indeksy (reguły z literatury, bez dostrajania; 2016–2026 = test po publikacji reguł)

| Strategia | 2016–2026 | Maks. spadek | Cała historia (od 1989 / 1999) | Maks. spadek |
|---|---|---|---|---|
| S&P 500 kupno i trzymanie | +14,1% | 34% | +11,2% | 55% |
| Nasdaq-100 kupno i trzymanie | +18,1% | 35% | +10,2% | 83% |
| S&P 500 2× z filtrem trendu 200 dni | +16,0% | 41% | +13,5% | 44% |
| **Nasdaq-100 2× z filtrem trendu 200 dni** | **+24,1%** | 41% | +16,2% | 70% |
| Nasdaq-100 3× z filtrem trendu 200 dni | +31,3% | 57% | +18,9% | 87% |
| Nasdaq-100 3× zawsze (bez filtra) | +32,2% | 81% | +1,2% | 100% |
| Dual Momentum (GEM) | +8,4% | 34% | +10,1% | 34% |

Symulacja ETF z dźwignią zgadza się z prawdziwymi TQQQ, QLD, UPRO, SSO (różnica 0,1–0,5 pp rocznie).

### 5. Pojedyncze spółki (momentum S&P 500, skład indeksu odtwarzany w czasie)

W latach 2013–2026, gdzie dane są wiarygodne, **żadna metoda wyboru spółek ani sektorów nie pobiła zwykłego S&P 500**
(+14,0% rocznie). Momentum było lepsze od 20 losowych spółek tylko o ok. 2 pp rocznie (statystycznie nieprzekonujące).
Starsze lata są zawyżone przez błąd przetrwania: losowe spółki „biły” wtedy indeks o 8 pp rocznie.

### Wnioski

- Żadna testowana metoda nie daje wiarygodnie „3% dziennie” ani +25% w 2 miesiące.
- Najwyższy udokumentowany zysk: ETF z dźwignią 2× na indeks z filtrem trendu 200 dni (ok. 13–24% rocznie),
  kosztem spadków po drodze 40–70%.
- Bot krypto zarabia mniej niż Nasdaq w ostatnich latach, ale ma inny rytm (zarabiał w bessie 2022), więc nadaje się jako
  dodatek obniżający spadki portfela.
- Wysoki % wygranych nie oznacza zysku. Liczy się stosunek średniej wygranej do średniej straty.

## Jak to działa (bot 1m, arena)

1. **Dane na żywo**: WebSocket Binance (transakcje, najlepsza cena kupna/sprzedaży, order book 20 poziomów, świece 1m), opóźnienie zwykle 20–200 ms.
2. **Cechy rynku**: kto agresywnie kupuje lub sprzedaje (order flow / CVD), skoki wolumenu, wsparcia i opory, trend, RSI, VWAP, sezonowość godzinowa, spread.
3. **Detektor „boomu”**: w ciągu sekund wykrywa skok wolumenu z ruchem ceny. Wtedy natychmiast sprawdza newsy („co mogło to wywołać?”) i każe botom ocenić sytuację, nie czekając na koniec minuty.
4. **Strategia**: kupno przy wsparciu albo na „zapłonie” wybicia, gdy przewagę przejmują kupujący. Wcześniejsze wyjście, gdy zaczyna dominować agresywna sprzedaż. Do tego stop-loss i trailing stop. Newsy działają tylko jako bezpiecznik.
5. **Ryzyko**: wielkość pozycji wynika z ryzyka (np. 1% kapitału), obowiązują dzienny limit straty, przerwa po serii strat, filtr spreadu i kill switch.
6. **Uczenie**: algorytm ewolucyjny na historii, potem arena 5 botów na żywo (na niby) z różnym poziomem ryzyka. Raz dziennie najgorsze boty zastępują potomkowie najlepszych.

## Szybki start (Windows, lokalnie)

```powershell
cd $HOME\Desktop\trackbot
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
copy .env.example .env

# 1. historia: 3 lata (archiwum ZIP Binance, ok. 2 min); im dłuższa historia, tym trudniej o przeuczenie
.\.venv\Scripts\python -m trackbot download --days 1095
# 2. raport sezonowości (np. "od 5 dni o 4:00 UTC rośnie")
.\.venv\Scripts\python -m trackbot analyze
# 3. nauka populacji botów na historii
.\.venv\Scripts\python -m trackbot evolve
# 4. test najlepszego bota
.\.venv\Scripts\python -m trackbot backtest --agent best
# 5. arena: 5 botów na żywo na niby + panel http://127.0.0.1:8080
.\.venv\Scripts\python -m trackbot arena
```

### Bot trendowy long/short (futures, 4h) – jedyny bot z dowodem na zysk

```powershell
# dane futures 15m + funding dla 10 monet (ok. 4 min)
.\.venv\Scripts\python -m trackbot download --market um --interval 15m --start 2020-09-01 --symbols BTCUSDT ETHUSDT SOLUSDT BNBUSDT XRPUSDT ADAUSDT DOGEUSDT LINKUSDT LTCUSDT AVAXUSDT
# walk-forward + nauka kandydata (ok. 3 min); raport w data/reports/research_*.md
.\.venv\Scripts\python -m trackbot research
# rodzina "powrót do średniej" (wysoki % wygranych) i test wielkości pozycji
.\.venv\Scripts\python -m trackbot research --family revert
# lista zapisanych botów (data/bots) – --build odświeża rejestr z wyników badań
.\.venv\Scripts\python -m trackbot bots --build
# boty z config trend.bots na żywo NA NIBY (dane futures w czasie rzeczywistym)
.\.venv\Scripts\python -m trackbot trend
```

Wyniki i zastrzeżenia: [docs/09_PROTOKOL_TESTOW.md](docs/09_PROTOKOL_TESTOW.md).

Handel prawdziwymi pieniędzmi: [docs/04_RYZYKO_I_PORTFEL.md](docs/04_RYZYKO_I_PORTFEL.md).
Darmowy serwer 24/7: [docs/06_HOSTING_ORACLE.md](docs/06_HOSTING_ORACLE.md).

## Komendy

| Komenda | Co robi |
|---|---|
| `download --days N` | pobiera świece 1m z Binance (z wolumenem agresywnych kupujących); powyżej 45 dni z miesięcznych paczek ZIP (data.binance.vision), końcówka przez REST |
| `analyze` | raport godzin i dni tygodnia oraz aktualne serie, zapis do `data/reports/` |
| `evolve` | uczy populację botów (trening i walidacja), zapis do `data/population.json`; cechy rynku liczone raz i trzymane w `data/cache/` |
| `backtest --agent best\|default\|N` | testuje bota na historii |
| `arena` | boty na żywo na niby, ewolucja raz na dobę, panel www, Telegram |
| `live` | prawdziwe zlecenia (najpierw testnet), działa tylko po spełnieniu 3 zabezpieczeń |
| `research [--family trend\|revert] [--stage wfo\|sizing\|final\|all] [--holdout [--use-sizing]]` | strategie long/short: walk-forward, test wielkości pozycji, nauka kandydata, ocena na danych odłożonych (max 3 próby) |
| `bots [--build]` | rejestr nauczonych botów (`data/bots/*.json`) ze statusem testów |
| `etf [--signal]` | ETF na indeksy: kupno i trzymanie, trend 200 dni z dźwignią 1x/2x/3x, Dual Momentum; `--signal` = dzisiejszy sygnał |
| `stocks` | momentum pojedynczych spółek S&P 500 (skład odtwarzany w czasie, kontrola losowa) i rotacja sektorów |
| `trend` | boty z `trend.bots` na żywo **na niby** na danych futures (stan w `data/trend_state.json`) |

**Kill switch:** utwórz plik `data/STOP`, żeby zablokować nowe pozycje (w trybie live bot zamknie też otwarte). Usuń plik, żeby wznowić.

## Dokumentacja

| Plik | Temat |
|---|---|
| [01_WYMAGANIA.md](docs/01_WYMAGANIA.md) | wymagania i status realizacji |
| [02_ARCHITEKTURA.md](docs/02_ARCHITEKTURA.md) | moduły, przepływ danych, jak dodać giełdę lub akcje |
| [03_STRATEGIA.md](docs/03_STRATEGIA.md) | metryki, taktyki i książki, na których bazuje strategia |
| [04_RYZYKO_I_PORTFEL.md](docs/04_RYZYKO_I_PORTFEL.md) | limity, podłączenie konta, bezpieczeństwo kluczy |
| [05_UCZENIE_BOTOW.md](docs/05_UCZENIE_BOTOW.md) | ewolucja, arena, porównanie ryzyka, przeuczenie |
| [06_HOSTING_ORACLE.md](docs/06_HOSTING_ORACLE.md) | darmowy serwer 24/7 krok po kroku |
| [07_DANE_I_OPOZNIENIA.md](docs/07_DANE_I_OPOZNIENIA.md) | co jest naprawdę w czasie rzeczywistym, a co nie (Yahoo, X) |
| [08_ROADMAPA.md](docs/08_ROADMAPA.md) | następne kroki i propozycje ulepszeń |
| [09_PROTOKOL_TESTOW.md](docs/09_PROTOKOL_TESTOW.md) | protokół testów i pełne wyniki wszystkich rund (krypto, ETF, spółki) |

## Struktura

```
trackbot/
  core/models.py         wspólne typy (świeca, zlecenie, news)
  exchanges/             giełdy: binance.py (dane WS/REST), ccxt_broker.py (zlecenia), alpaca.py (akcje – plan)
  indicators/            ta.py, orderflow.py (CVD, nierównowaga, detektor boomu), levels.py, seasonality.py
  features.py            cechy rynku 1m – ten sam kod w backteście i na żywo
  strategy/              genome.py (mechanika genomu), params.py + pressure.py (bot 1m),
                         trend.py (wybicia z kanału), revert.py (powrót do średniej)
  risk/manager.py        twarde limity
  agent.py               bot 1m = strategia + portfel + ryzyko
  backtest.py, evolution.py   backtest i ewolucja bota 1m (pamięć podręczna cech)
  bars.py                backtest futures 15m: long/short, funding, stopy wewnątrz świecy, likwidacja
  sizing.py              wielkość pozycji: stałe ryzyko, Kelly, według obsunięcia, dźwignia
  research.py            protokół: walk-forward, test wielkości pozycji, dane odłożone (max 3 próby)
  trend_trader.py        zdarzeniowa wersja strategii (na żywo) – 1:1 z backtestem
  trend_live.py          kilka botów na żywo na niby (WebSocket futures /market/stream)
  bots.py                rejestr nauczonych botów (data/bots)
  etf.py                 ETF na indeksy: kupno i trzymanie, trend 200 dni 1x/2x/3x, Dual Momentum
  stocks.py              momentum spółek S&P 500 (skład w czasie, kontrola losowa) i rotacja sektorów
  engine.py, arena.py    silnik czasu rzeczywistego bota 1m, tryby arena i live
  news/                  RSS, Reddit, CryptoPanic, Fear&Greed, analiza wydźwięku
  notify/telegram.py, dashboard/
config/config.yaml       wszystkie ustawienia
data/                    historia, stan, baza SQLite, raporty, logi, boty (nie trafia do gita)
tests/                   19 testów: brak patrzenia w przyszłość, zgodność backtest = na żywo, koszty, funding
```
