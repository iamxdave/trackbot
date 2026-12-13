# 08. Roadmapa i propozycje ulepszeń

## Zrobione (2026-11-25)

- Historia z archiwum ZIP (3 lata 1m w 2 min, futures 15m + funding od 2020).
- Szybki backtest 1m (pamięć podręczna cech, pomijanie minut bez szans na sygnał) i poprawiona kara za mało transakcji.
- Newsy i order book usunięte z wyniku sygnału (nie da się ich nauczyć na historii); newsy zostały jako bezpiecznik.
- **Walk-forward** i protokół testów z danymi odłożonymi (docs/09_PROTOKOL_TESTOW.md).
- **Pozycje krótkie (futures)** i **wyższe interwały (15m/1h/4h)**: strategia trendowa `research` / `trend`.
- Bot trendowy przeszedł wszystkie kryteria (K1–K6). Działa na żywo na niby: `python -m trackbot trend`.

## Następne kroki dla bota trendowego (w tej kolejności)

1. **4–8 tygodni na niby** (`trend`): porównanie wyników z backtestem tego samego okresu (poślizg, funding, stopy na żywo).
2. **Zlecenia na testnecie futures** (ccxt `binanceusdm`, `reduceOnly`, dźwignia 1×, stop jako zlecenie STOP_MARKET na giełdzie).
3. Małe realne kwoty (np. 100–300 USDT) z ryzykiem 0,5–1% na transakcję.
4. Portfel więcej monet (np. 10 z badania): więcej niezależnych trendów to stabilniejszy wynik. Wymaga nowego badania według protokołu.
5. Ponowne badanie co 6–12 miesięcy na nowych danych, z nowym, nieużywanym okresem odłożonym.

## Starsze propozycje (bot 1m – bez dowodu na zysk)

Kolejność według stosunku wartości do pracy.

## Etap 1: lepsze sygnały „przed boomem” (najwięcej daje)

1. **Likwidacje i open interest z Binance Futures** (darmowe WebSockety). Kaskady likwidacji to paliwo największych ruchów. Rosnące OI razem z rosnącą ceną potwierdza ruch, a skrajny funding sygnalizuje przegrzanie.
2. **Order book: duże ściany i ich znikanie** (spoofing, absorpcja): ściana kupna, która „zjada” sprzedaż, wskazuje silne wsparcie.
3. **Korelacja BTC → altcoiny**: ruch BTC często wyprzedza ETH i SOL o sekundy. Bot może kupować altcoina po impulsie na BTC.
4. **Kalendarz makro**: wstrzymanie nowych pozycji 5 minut przed publikacją CPI lub decyzją FOMC.

## Etap 2: koszty i wykonanie

5. **Zlecenia limit/maker** z timeoutem zamiast market: o połowę niższa prowizja i brak spreadu. Wymaga obsługi częściowego wykonania.
6. Prowizje w BNB (-25%).
7. Stop-loss jako zlecenie na giełdzie (OCO), a nie tylko lokalnie, żeby chroniło pozycję także przy awarii serwera.

## Etap 3: zarabianie także na spadkach

8. **Pozycje krótkie przez futures** (USDⓈ-M). Bez dźwigni albo z dźwignią 1–2x. To podwaja okazje, ale zwiększa ryzyko (likwidacja, funding). Wymaga osobnego profilu ryzyka.

## Etap 4: inteligencja newsów

9. **Darmowy LLM** (Groq lub Gemini free tier) do oceny ważnych nagłówków: „czy to zmienia fundamenty? kierunek? siła?”. Uruchamiany tylko przy silnych newsach lub gwałtownych ruchach, bo zajmuje 0,5–2 s.
10. Telegram: nasłuch kanałów newsowych (np. przez Telethon) jako najszybsze darmowe źródło.

## Etap 5: akcje (NVDA, MU)

11. Moduł Alpaca (darmowy paper trading i dane IEX na żywo). Historia z Yahoo lub Alpaca.
12. Earnings calendar (wyniki kwartalne): największe ruchy NVDA i MU są po raportach.

## Etap 6: uczenie

13. **Walk-forward**: ewolucja na oknach przesuwnych (np. 60 dni nauki i 14 dni testu, powtarzane).
14. Osobne genomy dla reżimów rynku (trend wzrostowy, spadkowy, konsolidacja) i automatyczny wybór.
15. Ewentualnie uczenie ze wzmocnieniem (PPO): dopiero gdy ewolucja da stabilny dodatni wynik na walidacji.

## Propozycje do decyzji (pytania do Ciebie)

- Czy chcesz pozycje krótkie (futures)? Bez nich w rynku spadkowym bot najlepiej robi, gdy nic nie robi.
- Którą parę dodać? Altcoiny o mniejszej kapitalizacji mają większe boomy, ale też szerszy spread i więcej manipulacji.
- Czy raport dzienny ma przychodzić o stałej godzinie (np. 8:00 czasu PL)?
