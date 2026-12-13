# 05. Uczenie botów

## Dwa etapy

### 1. Ewolucja na historii (`python -m trackbot evolve`)

- Populacja (domyślnie 30 botów), każdy z innym genomem: wagami składowych, progami, stopami i ryzykiem.
- Na start: bot z parametrami domyślnymi, boty z profilami ryzyka 0,5%–3%, najlepsi z poprzedniej ewolucji i reszta losowo.
- Każde pokolenie: backtest na **70% danych (trening)**, ocena fitness, 4 najlepsze przechodzą bez zmian (elita), reszta to dzieci z turnieju, krzyżowania i mutacji.
- Na końcu top 10 jest sprawdzane na **30% danych, których nie widziały (walidacja)**. Ranking = 40% trening + 60% walidacja.
- Wynik trafia do `data/population.json` i raportu `data/reports/evolution_*.md`.

### 2. Arena na żywo (`python -m trackbot arena`)

- 5 botów handluje na niby na **tych samych danych na żywo**, z prawdziwym spreadem, poślizgiem i prowizją.
- Bot nr *i* dostaje genom z populacji i profil ryzyka `risk_profiles[i]`, dzięki czemu widzisz wprost, czy bot ryzykujący 3% radzi sobie lepiej niż ten ryzykujący 0,5%.
- Co `evolve_every_hours` (24 h) 2 najgorsze boty są zastępowane potomkami 2 najlepszych (krzyżowanie i mutacja, ryzyko też mutuje).
- Wszystko jest widoczne w panelu, raporcie dziennym i na Telegramie.

## Nagroda (fitness)

```
fitness = zwrot − 1,5 × maksymalne obsunięcie (drawdown) − kara za zbyt mało transakcji
```

- Kara za obsunięcie promuje boty, które zarabiają **stabilnie**, a nie na jednym szczęśliwym strzale.
- Kara za brak transakcji jest mała, bo „nie handluję, gdy nie ma okazji” to też dobra decyzja. Jest liczona najwyżej za 90 dni (`min_trades_cap_days`). Wcześniej przy 3 latach historii rosła do równowartości −200% zwrotu i zmuszała boty do częstego handlu, który zjadały prowizje.

## Ryzykowny kontra ostrożny: czego się spodziewać

- Przy ryzyku 3% zarówno zyski, jak i obsunięcia są ok. 3–6 razy większe niż przy 0,5%.
- Matematyka strat: -30% wymaga +43% do odrobienia, a -50% wymaga +100%. Dlatego agresywne boty często wygrywają przez kilka dni, a potem przegrywają.
- Porównuj **zwrot / max DD** (współczynnik Calmara), nie sam zwrot.

## Przeuczenie (overfitting): największy wróg

Ewolucja zawsze coś „znajdzie” w historii, także w czystym szumie. Zabezpieczenia:
1. Podział trening/walidacja: wybór oparty głównie na danych niewidzianych.
2. Ocena na kilku symbolach naraz (BTC, ETH, SOL): genom musi działać ogólnie.
3. Arena na żywo to prawdziwy test, bo przyszłości nie da się dopasować.
4. Używaj **długiej historii**: `download --days 1095` (3 lata, ok. 2 min pobierania). Powtarzaj ewolucję co 1–2 tygodnie.

Sygnał ostrzegawczy: trening +20%, walidacja -5%. Taki bot zapamiętał przeszłość, a nie nauczył się rynku.

## Pierwsze wyniki (90 dni danych, sierpień–listopad 2026)

Rynek w tym czasie: BTC −24,8%, ETH −33,3%, SOL −31,7%.

| | Wynik na walidacji (dane niewidziane) |
|---|---|
| Kupno i trzymanie (średnio 3 monety) | ok. −30% |
| Parametry domyślne (14 dni) | −4% do −6% |
| **Najlepszy bot po ewolucji (30 × 15)** | **−0,95%**, max DD 2,1%, 23 transakcje, 17% wygranych |

Wnioski:
- Ewolucja sama obniżyła ryzyko (najlepsze boty mają 0,25–0,9% na transakcję) i nauczyła boty handlować rzadko. W silnych spadkach bot, który może tylko kupować, chroni kapitał, ale nie zarabia.
- Niski odsetek wygranych przy małej stracie oznacza, że zyski są większe niż straty (trailing stop działa), ale prowizje 0,25% na transakcję zjadają przewagę.
- **Na tym etapie nie ma dowodu na zysk, więc nie włączaj trybu live na prawdziwe pieniądze.** Kolejne kroki z największym potencjałem: pozycje krótkie (futures), zlecenia maker (niższe koszty) oraz likwidacje i open interest jako sygnał (08_ROADMAPA.md).

## Wyniki na 3 latach (listopad 2023 – listopad 2026)

Trening: XI 2023 – XII 2025, walidacja: XII 2025 – XI 2026. BTC +57%, ETH −20%, SOL +18% za cały okres.

| Przebieg | Czas | Najlepszy: trening | Najlepszy: walidacja | DD (wal.) | Transakcje (wal.) |
|---|---|---|---|---|---|
| A: 30 × 15, stara kara za mało transakcji | 3 min 22 s | −15,8% | −12,9% | 16,0% | 327 |
| B: 30 × 15, kara ograniczona do 90 dni, szersze zakresy wyjść | 2 min 49 s | −1,3% | −3,2% | 5,2% | 90 |
| C: 60 × 40 (jak B) | 13 min 16 s | +0,7% (top 10: +0,5…+2,2%) | −2,1% (top 10: −1,6…−3,0%) | 3,2% | 107 |

Wnioski:
- Na treningu boty wychodzą na plus, na walidacji wszystkie są na minusie. To przeuczenie: większe przeszukiwanie znajduje przypadkowe wzorce.
- Bez żadnych kosztów najlepszy bot z B ma na walidacji tylko +0,2%. Sygnały ze świec 1m nie dają przewagi, a prowizje (ok. 0,25% za transakcję w obie strony) zamieniają ją w stratę.
- Pozycje zamknięte w ciągu 60 minut prawie zawsze przegrywają (wyjście „presja sprzedaży” i ciasny stop). Ewolucja sama wybiera dłuższe trzymanie i rzadszy handel.
- Wagi `w_book` i `w_news` nie dały się nauczyć (w historii nie ma order booka ani newsów), a działały na żywo. Dlatego zostały usunięte z wyniku. Newsy działają już tylko jako bezpiecznik (`news_veto` i wyjście przy złych newsach).
