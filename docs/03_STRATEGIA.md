# 03. Strategia, metryki i źródła wiedzy

## Idea: kupować przed „boomem”, sprzedawać, zanim tłum zacznie uciekać

Cena rośnie, gdy **agresywni kupujący** (zlecenia rynkowe) zjadają oferty sprzedaży szybciej, niż pojawiają się nowe. Binance oznacza stronę agresora przy każdej transakcji, więc widać to w czasie rzeczywistym, zanim pokaże to świeca lub wskaźnik oparty na cenie. To przewaga order flow nad klasyczną analizą techniczną.

## Składowe wyniku (każda w zakresie -1..1, wagi ewoluują)

| Składowa | Co mierzy | Skąd pomysł |
|---|---|---|
| `flow` | udział agresywnych kupujących w ostatnich 5 min (0,5 = równowaga) | order flow / tape reading |
| `cvd` | skumulowana delta wolumenu z 15 min, znormalizowana | Cumulative Volume Delta |
| `volume` | z-score wolumenu × kierunek ruchu (skok wolumenu w górę = kupujący) | Wyckoff: wolumen potwierdza ruch |
| `trend` | odległość ceny od EMA 240 (≈ 4 h) w jednostkach zakresu 15 min | Murphy, Elder: handluj z trendem |
| `support` | bliskość wsparcia (pivoty), wzmocniona liczbą odbić | klasyczne wsparcia i opory |
| `season` | czy o tej godzinie w ostatnich 7 dniach rynek częściej rósł, czy spadał | sezonowość intraday |
| `book` | nierównowaga 10 poziomów order booka (tylko na żywo) | mikrostruktura rynku |
| `news` | wydźwięk świeżych newsów, wygaszany z czasem (tylko na żywo) | analiza sentymentu |

Wynik = średnia ważona dostępnych składowych. W backteście nie ma order booka ani newsów, więc są pomijane, zamiast liczyć je jako zero.

## Wejście (tylko pozycje długie, spot)

Wszystkie warunki muszą być spełnione:
- wynik ≥ `entry_threshold`,
- `flow > 0` (kupujący mają przewagę),
- RSI ≤ `rsi_max` (nie kupujemy na szczycie wykupienia),
- trend ≥ `min_trend` (filtr reżimu: w silnym spadku bot nie łapie spadających noży),
- brak złych newsów (≤ `-news_veto`),
- jeden z dwóch setupów:
  - **support_bounce**: cena nad wsparciem w strefie `support_zone_atr`, stop pod wsparciem,
  - **ignition**: wybicie ponad szczyt z ostatniej godziny ze skokiem wolumenu (z ≥ `breakout_vol_z`),
- spread ≤ limitu. Jeśli jest szerszy, bot czeka do `entry_wait_sec` na lepszy moment.

## Wyjście

| Powód | Warunek |
|---|---|
| `stop_loss` | cena (bid) ≤ stop; stop co najmniej `min_stop_pct` od wejścia, żeby prowizje go nie zjadły |
| `trailing_stop` | po zysku ≥ `trail_activate_atr` stop podąża za szczytem w odległości `trail_atr` |
| `presja_sprzedazy` | „ludzie zaczynają sprzedawać”: udział kupujących < `exit_buy_ratio`, CVD < `-exit_cvd`, wolumen z > `exit_vol_z` |
| `odwrocenie_sygnalu` | wynik ≤ `-exit_score` |
| `zle_newsy` | wynik newsów ≤ `-news_veto` |
| `limit_czasu` | pozycja trzymana dłużej niż `max_hold_bars` minut |

## Jednostka „ATR”

Używamy **średniego zakresu ceny w 15 minut** zamiast klasycznego ATR z 1 minuty. Zakres 1-minutowy na BTC to ok. 0,05%, czyli mniej niż prowizja (0,1% w każdą stronę). Stopy liczone od niego wybijały bota szumem: pierwszy test dał 7% wygranych transakcji, po zmianie wyniki wyraźnie się poprawiły.

## Koszty: najważniejsza lekcja

- Binance spot: 0,1% za kupno + 0,1% za sprzedaż. Z poślizgiem i spreadem to **~0,25% na każdą transakcję w obie strony**.
- Strategia, która zarabia średnio 0,2% na transakcji, na realnym rynku **traci**.
- Sposoby obniżenia kosztów: płatność prowizji w BNB (-25%), zlecenia limit/maker (0,1% → 0,075% lub mniej, ale bez gwarancji wykonania), handel rzadziej i na większych ruchach.

## Książki i źródła

| Pozycja | Co z niej wzięliśmy |
|---|---|
| John J. Murphy, *Technical Analysis of the Financial Markets* | wsparcia i opory, trend, wolumen jako potwierdzenie |
| Larry Harris, *Trading and Exchanges* | mikrostruktura: spread, order book, kim są agresorzy |
| Richard Wyckoff (metoda) / Anna Coulling, *Volume Price Analysis* | relacja wolumenu do ruchu ceny, kumulacja i dystrybucja |
| Ernest Chan, *Algorithmic Trading* / *Quantitative Trading* | backtest, koszty, momentum kontra powrót do średniej |
| Marcos López de Prado, *Advances in Financial Machine Learning* | przeuczenie, walidacja na danych niewidzianych |
| David Aronson, *Evidence-Based Technical Analysis* | sceptycyzm: większość wzorców to przypadek, testuj statystycznie |
| Kevin Davey, *Building Winning Algorithmic Trading Systems* | walk-forward, ocena robustności, start od małych kwot |
| Van K. Tharp, *Trade Your Way to Financial Freedom* | wielkość pozycji wynikająca z ryzyka (R-multiple) |
| Mark Douglas, *Trading in the Zone* | dyscyplina: bot nie łamie reguł, człowiek często tak |
| Alexander Elder, *Trading for a Living* | zasada 2% i 6% (limity ryzyka na transakcję i miesiąc) |
