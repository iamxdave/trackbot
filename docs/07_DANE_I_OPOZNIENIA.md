# 07. Dane i opóźnienia: co jest naprawdę w czasie rzeczywistym

## Źródła danych

| Źródło | Czas rzeczywisty? | Koszt | Używamy do |
|---|---|---|---|
| **Binance WebSocket** | ✅ 10–150 ms | 0 | ceny, transakcje ze stroną agresora, order book, świece |
| Binance REST | ✅ | 0 | historia, uzupełnianie luk po zerwaniu połączenia |
| **Yahoo Finance** | ❌ | 0 | **nie do handlu**: brak oficjalnego API, częste blokady, dane z opóźnieniem. Ewentualnie historia akcji |
| **X (Twitter) API** | ✅, ale płatne | odczyt tylko w planach płatnych (od ok. 200 USD/mies.) | **nie używamy**; scraping łamie regulamin i często przestaje działać |
| RSS (CoinDesk, Cointelegraph, Decrypt, Bitcoin Magazine) | 🟡 1–5 min | 0 | newsy |
| Reddit (r/CryptoCurrency, r/Bitcoin) | 🟡 1–3 min | 0 | sentyment tłumu; bez klucza bywają blokady (bot to toleruje) |
| CryptoPanic | 🟡 ~1–2 min | darmowy klucz deweloperski | agregator newsów z oznaczeniem walut |
| Fear & Greed (alternative.me) | ❌ raz dziennie | 0 | kontekst nastroju rynku |

## Szczera ocena „milisekund”

- **Fundusze HFT** reagują w mikrosekundach, z serwerami fizycznie obok giełdy. Z nimi nie wygramy i nie próbujemy.
- **Newsy zawsze przychodzą za późno na pierwszy ruch.** Zanim artykuł trafi do RSS, rynek zwykle już zareagował. Dlatego bot:
  1. **Najpierw reaguje na order flow** (skok agresywnych zakupów w ciągu 5 s). To jest moment „przed boomem” dostępny dla nas.
  2. **Potem sprawdza newsy**, żeby ocenić, czy ruch ma paliwo (np. zatwierdzenie ETF) i warto go trzymać, czy to szum lub pułapka.
  3. **Zły news blokuje wejście** albo wymusza wcześniejsze wyjście.
- Realne opóźnienie bota od ruchu rynku do zlecenia to ok. **100–500 ms**. Wystarczy przy ruchach trwających minuty i godziny (na tym się skupiamy), a za mało do arbitrażu i scalpingu na tickach.

## Skąd naprawdę przychodzi pierwsza informacja (pomysły na przyszłość)

| Źródło | Szybkość | Darmowe? |
|---|---|---|
| Strumień likwidacji Binance Futures (`!forceOrder@arr`) | ms | ✅ |
| Open interest i funding rate (Binance Futures REST/WS) | sekundy | ✅ |
| Duże transfery on-chain na giełdy (np. Whale Alert) | sekundy do minut | częściowo |
| Telegram/Discord kanałów newsowych (np. Tree News, Wu Blockchain) | sekundy | ✅, wymaga klienta Telegram |
| Kalendarz makro (CPI, FOMC): godziny znane z góry | – | ✅ |

Te źródła są w roadmapie. Likwidacje i open interest dają najwięcej, bo duże ruchy na krypto to często kaskady likwidacji.
