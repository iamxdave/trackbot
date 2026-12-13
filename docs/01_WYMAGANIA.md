# 01. Wymagania

Status: ✅ zrobione · 🟡 częściowo / uproszczone · ⏳ w planach (patrz 08_ROADMAPA.md)

## Wymagania funkcjonalne

| # | Wymaganie | Status | Uwagi |
|---|---|---|---|
| F1 | Projekt modularny: rynek, giełda, strategia, ryzyko, newsy i powiadomienia jako osobne moduły | ✅ | interfejsy `MarketFeed` i `Broker` w `exchanges/base.py` |
| F2 | Start na krypto (Binance), później akcje (NVDA, MU) | ✅ / ⏳ | akcje przez Alpaca (szkic w `exchanges/alpaca.py`) |
| F3 | Dane w czasie rzeczywistym przez WebSocket | ✅ | aggTrade, bookTicker, depth20@100ms, kline_1m |
| F4 | Darmowe API, bez subskrypcji | ✅ | Binance, RSS, Reddit, alternative.me; CryptoPanic opcjonalnie (darmowy klucz) |
| F5 | Yahoo Finance | 🟡 | nie nadaje się do handlu na żywo (opóźnienia, brak oficjalnego API); planowane tylko do historii akcji |
| F6 | Newsy z X pod nazwą aktywa | ❌ → zamiennik | odczyt z X API jest płatny; zamiast tego RSS, Reddit i CryptoPanic (07_DANE_I_OPOZNIENIA.md) |
| F7 | Analiza wsparć i oporów | ✅ | pivoty z siłą poziomu (liczba odbić) |
| F8 | Kupno, gdy ludzie kupują dużo | ✅ | udział agresywnych kupujących, CVD, skok wolumenu, nierównowaga order booka |
| F9 | Wczesna sprzedaż, gdy ludzie zaczynają sprzedawać | ✅ | wyjście `presja_sprzedazy` i `odwrocenie_sygnalu` oraz trailing stop |
| F10 | Przy gwałtownym ruchu: natychmiastowe sprawdzenie newsów i możliwej przyczyny | ✅ | `BurstDetector` (okno 5 s) uruchamia `NewsHub.check_now()` i zdarzenie „explain” |
| F11 | Podłączenie konta do handlu prawdziwymi pieniędzmi | ✅ | ccxt + klucze API (tylko handel, bez wypłat), najpierw testnet |
| F12 | Kilka botów (np. 5) uczonych na niby, nagradzanych, z wyborem najlepszego | ✅ | ewolucja na historii + arena na żywo z ewolucją co 24 h |
| F13 | Metryki i taktyki z literatury | ✅ | 03_STRATEGIA.md |
| F14 | Kontrola ryzyka i kwoty inwestycji | ✅ | `risk/manager.py`, osobne limity paper/live, budżet `max_capital_usdt` |
| F15 | Porównanie botów bardziej i mniej ryzykownych | ✅ | `arena.risk_profiles` (0,5%–3%), raport ewolucji pokazuje ryzyko a wynik |
| F16 | Wymagania w plikach MD | ✅ | folder `docs/` |
| F17 | Darmowy hosting, praca codziennie 24/7 | ✅ | Oracle Cloud Always Free + Docker `restart: unless-stopped` |
| F18 | Analiza zachowania rynku i powiązań czasowych (np. „od 4 dni o 4:00 rośnie”) | ✅ | `analyze`, cecha `seasonal`, serie w panelu i raporcie dziennym |
| F19 | Spread i wybór korzystnego momentu wejścia | ✅ | filtr spreadu; przy zbyt szerokim spreadzie bot czeka do `entry_wait_sec` |
| F20 | Panel www i powiadomienia | ✅ | panel z odświeżaniem co 2 s, Telegram |

## Wymagania niefunkcjonalne

| # | Wymaganie | Realizacja |
|---|---|---|
| N1 | Reakcja w milisekundach lub sekundach | Dane 20–200 ms, decyzja kilka do kilkudziesięciu ms, zlecenie 50–300 ms. Newsy: sekundy do minut (07_DANE_I_OPOZNIENIA.md) |
| N2 | Odporność na zerwanie połączenia | automatyczny reconnect z backoffem i uzupełnianiem brakujących świec |
| N3 | Trwałość stanu | `data/arena_state.json`, `data/live_state.json`, SQLite `data/trackbot.db` |
| N4 | Bezpieczeństwo | sekrety tylko w `.env`, klucze bez wypłat, panel na localhost i tunel SSH, opcjonalny token |
| N5 | Powtarzalność | ten sam kod cech i decyzji w backteście i na żywo; ziarno losowe w ewolucji |
| N6 | Testy | `pytest` (wskaźniki, brak patrzenia w przyszłość, ryzyko, prowizje, ewolucja) |
| N7 | Koszt | 0 zł (Oracle Free, darmowe API); prowizje giełdy płacisz tylko w trybie live |
