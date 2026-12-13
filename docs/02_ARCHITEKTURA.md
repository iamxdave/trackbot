# 02. Architektura

## Przepływ danych (tryb na żywo)

```
Binance WebSocket ──► engine.py ──────────────────────────────────────────────┐
  aggTrade      ──► BurstDetector (okno 5 s) ──► "boom!" ──► NewsHub.check_now()│
  bookTicker    ──► Agent.on_tick(): stop-loss, trailing, czekanie na spread  │
  depth20@100ms ──► nierównowaga order booka                                  │
  kline_1m      ──► features.compute_features() ──► Agent.on_candle()         │
                                                         │                    │
NewsHub (RSS/Reddit/CryptoPanic/F&G) ──► wynik newsów ───┘                    │
                                                                              ▼
      Agent: PressureStrategy (sygnał) ► RiskManager (zgoda + wielkość) ► OrderIntent
                                                                              │
                     PaperExecutor (arena, na niby) albo LiveExecutor (ccxt, prawdziwe)
                                                                              │
                     SQLite (transakcje, kapitał, zdarzenia) · panel www · Telegram
```

## Moduły

| Moduł | Odpowiedzialność | Jak wymienić lub rozszerzyć |
|---|---|---|
| `exchanges/base.py` | interfejsy `MarketFeed` (dane) i `Broker` (zlecenia) | nowa giełda lub rynek = nowa klasa z tymi metodami |
| `exchanges/binance.py` | WebSocket i REST Binance | — |
| `exchanges/ccxt_broker.py` | zlecenia na ~100 giełdach przez ccxt | `live.exchange: kraken` / `bybit` itd. |
| `features.py` | wszystkie cechy rynku, **jeden kod dla backtestu i trybu na żywo** | dodaj cechę w `compute_features` i `ROW_KEYS` |
| `strategy/` | genom (`params.py`) i logika (`pressure.py`) | nowa strategia = klasa z `entry_signal` i `exit_reason` |
| `risk/manager.py` | twarde limity niezależne od strategii | wartości w `config.yaml` |
| `agent.py` | bot: portfel, pozycje, statystyki, zapis stanu | — |
| `evolution.py`, `backtest.py` | nauka na historii | — |
| `arena.py` | kontrolery trybów: arena i live | — |
| `news/` | źródła newsów i analiza wydźwięku | nowe źródło = metoda `poll_*` w `hub.py` |

## Budżet opóźnień (realistyczny, serwer we Frankfurcie lub w Polsce)

| Etap | Czas |
|---|---|
| Transakcja na giełdzie → wiadomość WebSocket u nas | 10–150 ms |
| Wykrycie boomu (BurstDetector) | < 0,1 ms na transakcję |
| Przeliczenie cech (1000 świec) | 10–40 ms |
| Decyzja 5 botów | < 1 ms |
| Zlecenie REST → potwierdzenie z giełdy | 50–300 ms |
| **Razem: od ruchu rynku do zlecenia** | **~100–500 ms** |

Średnie opóźnienie danych (`Opóźn. ms`) widać w panelu. Jeśli zegar serwera jest źle ustawiony, ta liczba będzie przekłamana, więc włącz NTP.

## Dodanie akcji (NVDA, MU)

1. Zaimplementuj `AlpacaFeed(MarketFeed)` i `AlpacaBroker(Broker)` w `exchanges/alpaca.py`.
2. Strategię i ryzyko zostaw bez zmian. Zmienia się tylko źródło `taker_buy`: IEX nie podaje strony agresora, więc trzeba ją przybliżyć regułą tick.
3. Dodaj filtr godzin sesji (15:30–22:00 czasu polskiego) i zamykanie pozycji przed końcem sesji.
4. Historię akcji można brać z Alpaca albo z Yahoo (`yfinance`), bo do historii opóźnienie nie przeszkadza.
