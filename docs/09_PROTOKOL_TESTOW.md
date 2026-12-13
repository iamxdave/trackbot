# 09. Protokół testów: kiedy bot „naprawdę zarabia”

Ewolucja przetestuje tysiące wariantów, a przy tylu próbach zawsze któryś wyjdzie na plus przez przypadek.
Dlatego reguły ustalam **przed** pierwszym testem i **nie wolno ich zmieniać**, kiedy wyniki są już znane.

Zapisano: 2026-11-25, przed uruchomieniem jakiegokolwiek testu nowej strategii.

## Dane i podział

Rynek: Binance USDⓈ-M futures (perpetual): pozycje długie i krótkie, bez dźwigni (max 1× kapitału na pozycję).
Świece 15m z archiwum data.binance.vision i rzeczywiste stawki finansowania (funding co 8 h).

| Zbiór | Monety | Okres | Do czego |
|---|---|---|---|
| **DEV** | BTC, ETH, SOL | 2021-01-01 → 2024-12-31 | nauka, walk-forward, wszystkie eksperymenty |
| **HOLDOUT-CZAS** | BTC, ETH, SOL | 2025-01-01 → 2026-11-25 | tylko końcowa ocena |
| **HOLDOUT-MONETY** | BNB, XRP, ADA, DOGE, LINK, LTC, AVAX | 2021-01-01 → 2026-11-25 | tylko końcowa ocena (monet nigdy nie użyto w nauce) |

Zasady:
- Na zbiorach HOLDOUT nie wolno niczego uczyć ani wybierać.
- Na HOLDOUT można sprawdzić **najwyżej 3 wersje strategii**. Każde sprawdzenie jest zapisane w raporcie, także nieudane.
- Jeśli żadna z 3 wersji nie przejdzie, wynik brzmi „brak dowodu na zysk”. Kryteriów się nie zmienia.

## Koszty (realistyczne, nie optymistyczne)

- prowizja taker 0,05% za stronę (Binance futures, VIP0, bez rabatu BNB)
- poślizg 3 bps i połowa spreadu 0,5 bps za stronę
- rzeczywisty funding z historii (pozycja długa płaci dodatni funding, krótka go dostaje)
- wejście i wyjście po cenie otwarcia **następnej** świecy po sygnale (bez patrzenia w przyszłość)
- stop-loss wykonany po cenie stopu, a przy luce cenowej po gorszej cenie otwarcia

## Kryteria: wszystkie muszą być spełnione

| # | Kryterium | Próg |
|---|---|---|
| K1 | Walk-forward na DEV: nauka na danych do początku półrocza, test na tym półroczu (2023 H1, 2023 H2, 2024 H1, 2024 H2), średnio z 3 monet | łącznie > 0, profit factor ≥ 1,15, min. 3 z 4 półroczy na plus |
| K2 | HOLDOUT-CZAS (portfel BTC/ETH/SOL, równy podział kapitału) | zwrot > 0, profit factor ≥ 1,2, min. 50 transakcji, max obsunięcie < 25% |
| K3 | HOLDOUT-MONETY | średni zwrot > 0 i min. 5 z 7 monet na plus |
| K4 | Statystyka: bootstrap zwrotów transakcji z HOLDOUT (CZAS + MONETY), 10 000 losowań | P(średnia ≤ 0) < 5% |
| K5 | Odporność: koszty ×2 (prowizja 0,10% + 6 bps poślizgu) | HOLDOUT-CZAS nadal ≥ 0 |
| K6 | Odporność: 30 wariantów z parametrami zmienionymi losowo o ±20% | min. 75% wariantów na plus na HOLDOUT-CZAS |

Zwykłe kupno i trzymanie podaję w raporcie tylko dla porównania. Bot nie musi go pobić, bo gra w obie strony i z dużo mniejszym ryzykiem.

## Czego te kryteria NIE gwarantują

Przejście wszystkich testów oznacza, że wynik jest **mało prawdopodobny jako przypadek**. Nie oznacza, że przewaga będzie trwać:
rynki się zmieniają. Dlatego po przejściu testów obowiązuje nadal: arena na niby, potem testnet, potem małe kwoty.

## Wyniki (2026-11-25)

### Przebieg badań na DEV (dozwolone eksperymenty)

| Wersja procedury | K1 walk-forward | Kandydat | Decyzja |
|---|---|---|---|
| v1: ocena = roczny zwrot − DD, ryzyko ewoluuje | +40,9%, PF 1,43, 3/4 | ryzyko 0,25%, zwrot +0,8% w 4 lata | odrzucone: ewolucja wybiera skrajne ryzyko, kandydat bezużyteczny |
| v2: ryzyko stałe 1%, ocena = Sharpe | +27,4%, PF 1,80, 4/4 | 4h long | wybór kandydata niestabilny |
| v3: jak v2 + wybór odpornego kandydata (sąsiedzi ±20%) | +20,4%, PF 1,69, 3/4 | 4h long (prawie ten sam co v2) | **sprawdzone na HOLDOUT** |

Kandydat: `4h long | wejście 62 świece (ok. 10 dni), wyjście 45, EMA 248, ER >= 0,12 | stop 2,1 ATR, trailing 5,3 ATR, max 480 świec`.
Ewolucja mogła wybrać także pozycje krótkie (w walk-forward często wybierała long+short), ale na całym DEV najlepiej wypadły same długie.

### Próba 1 z 3 na danych odłożonych: wszystkie kryteria SPEŁNIONE

| # | Wynik | Próg |
|---|---|---|
| K1 | +20,4%, PF 1,69, 3/4 półroczy | ✅ |
| K2 | BTC/ETH/SOL 2025-01 → 2026-11: **+5,3%**, max DD 8,2%, PF 1,39, 62 transakcje (kupno i trzymanie: −36% do −63%) | ✅ |
| K3 | 7 obcych monet 2021–2026: średnio **+55,3%**, 5/7 na plus | ✅ |
| K4 | bootstrap 567 transakcji: P = 0,002 | ✅ |
| K5 | koszty ×2: +4,2% | ✅ |
| K6 | 30/30 wariantów ±20% na plus (od +1,7% do +8,5%) | ✅ |

Pełny raport: `data/reports/research_20261125_200036.md`. Po pozytywnym wyniku dalsze próby na holdoutach nie są wykonywane:
każda kolejna „poprawka” byłaby dopasowaniem do danych testowych.

### Dodatkowe sprawdzenia (czy to nie błąd)

- **Niezależny backtest** (inny kod, świece 4h): na wszystkich 10 monetach te same liczby transakcji, zwroty różne najwyżej o 0,4 pp.
- **Bot na żywo = backtest**: zdarzeniowy `TrendTrader` odtwarza historię świeca po świecy z identycznymi transakcjami (test automatyczny).
- **Brak patrzenia w przyszłość**: wynik do chwili T nie zmienia się po usunięciu danych po T (test automatyczny, 3 interwały).

### Uczciwe zastrzeżenia

- Zysk w 2025–2026 jest **skromny** (+5,3% w 23 miesiące przy ryzyku 1% na transakcję) i opiera się na kilku dużych trendach:
  bez 3 najlepszych transakcji wynik byłby ujemny. Trafia ok. 31% transakcji: małe straty, rzadkie duże zyski.
- Same dane 2025–2026 (62 transakcje) to za mało na pewność statystyczną (P = 0,19). Mocny dowód daje połączenie z 7 monetami,
  ale te monety w latach 2021–2024 są skorelowane z BTC/ETH/SOL z okresu nauki.
- Kwartały bywają ujemne (np. 2025-Q4 i 2026-Q1). Trzeba się liczyć z miesiącami strat.
- Strategia gra tylko w górę: w spadkach głównie czeka (filtr EMA), dlatego straciła mało, gdy rynek spadał o 36–63%.

## Runda 2: dynamiczne ryzyko i strategia z wysokim % wygranych (zapisano przed testami, 2026-11-25)

Cel użytkownika: dużo wyższy zysk (np. +25% w 2 miesiące) i ponad 51% wygranych transakcji.

Zasady rundy 2:
- **Wielkość pozycji (ryzyko, dźwignia)** wybieram wyłącznie na okresach testowych walk-forward z DEV (2023–2024).
  Każde półrocze gra strategia nauczona przed nim, więc te wyniki są „poza nauką”.
  Reguła wyboru: najwyższa mediana zwrotu 2-miesięcznego, przy max obsunięciu portfela ≤ 40% i bez spadku kapitału poniżej 50%.
- **Strategia powrotu do średniej** (rodzina `revert`) przechodzi ten sam proces: walk-forward na DEV, nauka na całym DEV,
  wymóg min. 51% wygranych w ocenie.
- Pozostałe próby na danych odłożonych: **2** (próba 2: strategia trendowa + wybrana wielkość pozycji,
  próba 3: strategia `revert`). Kryteria K2–K6 bez zmian; K2 i K5 liczone przy wybranej wielkości pozycji.
- Dodatkowy, świeży zbiór **HOLDOUT-NOWE**: TRX, DOT, ATOM, NEAR, UNI, ETC, FIL, AAVE, XLM, BCH (2021–2026), pokazywany
  informacyjnie przy próbach 2 i 3.
- Raportuję też szansę na +25% w 2 miesiące i szansę na stratę ponad 50% (z rzeczywistych okresów 2-miesięcznych).

### Wyniki rundy 2

**Wielkość pozycji** (strategia trendowa, okresy testowe walk-forward 2023–2024, portfel BTC/ETH/SOL; 48 wariantów):

| Wariant | Zwrot 2 lata | Średnio / mies. | Średnio / dzień | Max DD | Szansa +25% w 2 mies. | Szansa straty w 2 mies. |
|---|---|---|---|---|---|---|
| stałe 1% | +21% | +0,8% | +0,03% | 8% | 0% | 43% |
| stałe 3% | +58% | +1,9% | +0,06% | 24% | 3% | 44% |
| **stałe 8% (wybrane według reguły)** | +106% | +3,1% | +0,10% | 36% | 16% | 46% |
| stałe 8%, dźwignia do 5× | +153% | +4,0% | +0,13% | **54%** | 24% | 47% |
| Kelly (uczy się ryzyka z ostatnich transakcji) | +12% | +0,5% | +0,02% | 14% | 0% | 44% |
| według obsunięcia (4% → 0,5%) | +76% | +2,4% | +0,08% | 27% | 5% | 46% |

**Próba 2 z 3 (trend + ryzyko 8%)**: HOLDOUT-CZAS **+9,5%** (przy 1%: +5,3%), max DD **25,9%** → K2 **niespełnione** (próg DD 25%).
Pozostałe kryteria spełnione. Ryzyko ×8 dało zysk tylko ×1,8, a obsunięcie ×3: w rynku bez wyraźnych trendów większe
ryzyko głównie powiększa serie strat. Średnio miesięcznie +0,4%, szansa +25% w 2 miesiące: 0%.
HOLDOUT-NOWE (10 świeżych monet, ryzyko 1%): średnio **+18,2%** w latach 2021–2026, 6/10 na plus.

**Strategia powrotu do średniej (`revert`, wymóg ≥ 51% wygranych)**: walk-forward **−1,5%**, PF 0,75, **64% wygranych**,
1/4 półroczy na plus → K1 niespełnione, więc bez próby na holdoucie (próba 3 niewykorzystana).
Wniosek: wysoki % wygranych nie oznacza zysku. Wygrane były małe, a pojedyncze przegrane duże.

**Funding (pozycja bez ryzyka ceny: moneta kupiona + taki sam short na kontrakcie)**, 10 monet, statystyka rynku:
71–87% rozliczeń dodatnich (BNB tylko 26%), średnio rocznie: 2021 +35,9%, 2022 −4,0%, 2023 +6,1%, 2024 +11,6%,
2025 +3,1%, 2026 +2,0% (przed kosztami ok. 0,3%). Bardzo wysoki % „wygranych”, ale ostatnio zysk na poziomie lokaty.

**Wniosek rundy 2**: na tych danych żadna testowana metoda nie daje wiarygodnie +25% w 2 miesiące ani +3% dziennie.
Najlepszy wynik z dowodem to strategia trendowa przy ryzyku 1–3%: kilka do kilkunastu procent rocznie w słabym rynku,
więcej w hossie, z okresami strat.

## Runda 3: ETF na indeksy, także z dźwignią (zapisano przed testami, 2026-11-25)

Cel użytkownika: średnio 20%+ rocznie. Testuję **gotowe reguły z literatury, bez dostrajania żadnego parametru**:

| Strategia | Źródło | Reguła |
|---|---|---|
| Kupno i trzymanie S&P 500 / Nasdaq-100 | punkt odniesienia | zawsze w indeksie (z dywidendami) |
| Trend 200 dni (1×, 2×, 3×) | M. Gayed, M. Bilello: „Leverage for the Long Run” (2016) | indeks (z dźwignią L) gdy cena > średnia 200 dni, inaczej bony skarbowe |
| Dual Momentum (GEM) | G. Antonacci: „Dual Momentum Investing” (2014) | co miesiąc: jeśli akcje USA za 12 mies. > bony – lepsze z (USA, świat), inaczej obligacje |

Zasady symulacji:
- sygnał na zamknięciu dnia t, transakcja na zamknięciu dnia t+1 (pełny dzień opóźnienia)
- ETF z dźwignią L: L × dzienny zwrot indeksu − (L−1) × stopa bonów − opłata 0,95% rocznie − 0,5% rocznie × (L−1) za finansowanie;
  symulację sprawdzam na prawdziwych TQQQ, UPRO, QLD, SSO
- koszt każdej zmiany pozycji 0,1%; gotówka zarabia stopę 3-miesięcznych bonów USA (^IRX); bez podatków (IKE)
- okresy: **przed publikacją** (S&P 500 1988–2015, Nasdaq-100 1999-03–2015) i **po publikacji 2016-01 → 2026-11**,
  czyli prawdziwy test poza próbą dla reguł opublikowanych w latach 2014–2016

Raportuję: średni roczny zwrot (CAGR), najgorszy rok, maks. obsunięcie, % lat na plus, liczbę lat z wynikiem ≥ 20%.

### Wyniki rundy 3 (raport: data/reports/etf_*.md, polecenie `python -m trackbot etf`)

Symulacja ETF z dźwignią zgadza się z prawdziwymi funduszami: TQQQ +38,0% vs symulacja +38,0%, QLD +23,3% vs +23,4%,
UPRO +30,6% vs +31,1%, SSO +14,8% vs +15,1% rocznie.

| Strategia | Po publikacji 2016–2026 | Maks. spadek (2016–26) | Przed publikacją | Maks. spadek (przed) | Cała historia |
|---|---|---|---|---|---|
| S&P 500 kupno i trzymanie | +14,1% | 34% | +10,0% | 55% | +11,2% |
| S&P 500 trend 200 dni 2x | +16,0% | 41% | +12,5% | 44% | +13,5% |
| S&P 500 trend 200 dni 3x | +21,5% | 56% | +15,7% | 62% | +17,4% |
| Nasdaq-100 kupno i trzymanie | +18,1% | 35% | +5,3% | 83% | +10,2% |
| **Nasdaq-100 trend 200 dni 2x** | **+24,1%** | 41% | +11,5% | **70%** | +16,2% |
| Nasdaq-100 trend 200 dni 3x | +31,3% | 57% | +11,5% | **87%** | +18,9% |
| Nasdaq-100 3x zawsze | +32,2% | 81% | −14,9% | **100%** | +1,2% |
| Dual Momentum (GEM) | +8,4% | 34% | +11,2% | 20% | +10,1% |

Wnioski:
- 20%+ rocznie po publikacji reguł dały: Nasdaq-100 trend 2x (+24%) i 3x (+31%) oraz S&P 500 trend 3x (+22%).
- Ta sama strategia przed 2016 (krach dot-comów, kryzys 2008) dawała ok. 11–16% przy spadkach do 62–87%.
  Wybór Nasdaq zamiast S&P 500 jest częściowo mądrością po fakcie (wiemy, że technologia wygrała ostatnią dekadę).
- Filtr trendu nie zwiększa zysku bez dźwigni (1x jest gorsze niż trzymanie), ale obcina katastrofy:
  „3x zawsze” na Nasdaq-100 w krachu dot-comów straciło 100%, z filtrem 200 dni −87% w najgorszym momencie.
- Dual Momentum po publikacji wypadło słabiej niż samo trzymanie S&P 500.
- Najbardziej odporne na historię: **S&P 500 trend 200 dni 2x–3x** (13–17% rocznie przez 37 lat).

## Runda 4: pojedyncze spółki i sektory (zapisano przed testami, 2026-11-25)

Największe ryzyko błędu: **błąd przetrwania** (test dzisiejszych spółek wstecz zawyża wyniki, bo upadłe spółki znikają z danych).
Zabezpieczenia:
- skład S&P 500 odtwarzany w czasie z historii zmian indeksu (Wikipedia: „Historical components of the S&P 500”);
  raportuję, ile spółek ma skład w każdym roku i dla ilu brakuje notowań (spółki upadłe / przejęte)
- **kontrola: 20 losowych spółek z tej samej puli** (średnia z 50 losowań). Jeśli losowe wychodzą lepiej niż indeks,
  różnica pokazuje skalę błędu danych. Liczy się przewaga strategii **nad losowymi**, nie nad indeksem.
- **rotacja sektorów** na 9 funduszach sektorowych SPDR (od 1999) – bez błędu przetrwania

Reguły (z literatury, bez dostrajania):
- **Momentum spółek** (Jegadeesh i Titman 1993): na koniec miesiąca ranking spółek z indeksu według zwrotu z ostatnich
  12 miesięcy z pominięciem ostatniego; kupno 20 najlepszych po równo; wariant z filtrem trendu (S&P 500 < średnia 200 dni
  → gotówka). Reguła opublikowana w 1993 r., więc cały test od 2000 r. jest „po publikacji”.
- **Rotacja sektorów** (M. Faber, „Relative Strength Strategies for Investing”, 2010): co miesiąc 3 sektory z najlepszym
  momentum 12–1, po równo; wariant z filtrem trendu. Lata 2011–2026 = po publikacji.
- transakcja na następnej sesji po sygnale, koszt 0,1% od obrotu, gotówka = bony USA, bez podatków i dźwigni
- spółka bez dalszych notowań w trakcie miesiąca: sprzedaż po ostatniej cenie (to łagodzi upadłości → kontrola losowa
  ma ten sam błąd, więc porównanie z nią pozostaje uczciwe)
- okresy: 2000–2012, 2013–2026 i całość

### Wyniki rundy 4 (raport: data/reports/stocks_*.md, polecenie `python -m trackbot stocks`)

Jakość danych: ze 861 spółek, które były w S&P 500 od 1998 r., notowania ma 658. W 2000 r. ranking obejmował tylko 294
z 514 spółek, w 2026 r. 496 z 503. **Błąd przetrwania jest duży w latach 2000–2012**: 20 losowych spółek +10,1% rocznie
przy S&P 500 +1,9%.

| Strategia | 2000–2012 | 2013–2026 | Całość | Maks. obsunięcie |
|---|---|---|---|---|
| S&P 500 kupno i trzymanie | +1,9% | **+14,0%** | +8,1% | 55% |
| Momentum 20 spółek | +11,6% | +12,8% | +12,4% | 63% |
| Momentum 20 spółek + filtr trendu | +19,0% | +6,1% | +12,3% | 48% |
| Wszystkie spółki po równo (kontrola) | +13,2% | +13,1% | +13,2% | 55% |
| 20 losowych spółek (kontrola) | +10,1% | +10,6% | +10,5% | 58% |
| Rotacja sektorów (top 3) | +5,1% | +13,2% | +9,3% | 46% |
| Sektory po równo (kontrola) | +4,8% | +12,9% | +9,0% | 53% |

Wnioski:
- Momentum spółek jest lepsze od losowych tylko o 1,5–2,2 pp rocznie (lepsze niż 78–88% losowań, czyli statystycznie
  nieprzekonujące) i **nie lepsze niż zwykłe kupienie wszystkich spółek po równo**.
- W okresie z dobrymi danymi (2013–2026) **żadna strategia wyboru spółek ani sektorów nie pobiła zwykłego S&P 500**.
- Świetny wynik „momentum + filtr trendu” z 2000–2012 (+19%) nie powtórzył się po 2013 (+6%): to błąd danych plus szczęście
  (filtr ominął krach 2008), a nie trwała przewaga.
- Rotacja sektorów nie daje przewagi nad sektorami po równo.
