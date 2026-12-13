# 04. Ryzyko i podłączenie konta

## Limity (config/config.yaml → `risk`)

| Limit | Arena (na niby) | **Live (prawdziwe)** | Znaczenie |
|---|---|---|---|
| `max_risk_per_trade` | 3% | **1%** | max strata na jednej transakcji, jeśli zadziała stop |
| `max_daily_loss` | 6% | **3%** | po takiej stracie w ciągu dnia (UTC) brak nowych pozycji do północy UTC |
| `max_position_pct` | 50% | **25%** | max wartość jednej pozycji względem kapitału |
| `max_open_positions` | 3 | **2** | ile symboli naraz |
| `max_consecutive_losses` → `cooldown_minutes` | 6 → 60 min | **4 → 120 min** | przerwa po serii strat |
| `min_stop_pct` | 0,4% | **0,5%** | stop nie może być bliżej, bo zjadłyby go prowizje |
| `max_spread_bps` | 5 | **3** | nie wchodzimy przy szerokim spreadzie |
| `live.max_capital_usdt` | – | **100** | bot widzi najwyżej tyle, nawet jeśli na koncie jest więcej |

**Wielkość pozycji** = kapitał × ryzyko% / (cena wejścia − stop), obcięta limitem pozycji i dostępną gotówką.
Przykład: 1000 USDT, ryzyko 1% (10 USDT), stop 2% pod ceną, czyli pozycja 500 USDT, przycięta do 25% = 250 USDT.

Genom bota też ma parametr `risk_per_trade`, ale w trybie live **zawsze obowiązuje górny limit z configu**.

## Kill switch

- Utwórz plik `data/STOP`: od razu brak nowych pozycji. W trybie live, przy `close_on_kill_switch: true`, bot zamyka też otwarte pozycje.
- Usuń plik, żeby wznowić. Na serwerze: `touch data/STOP` / `rm data/STOP`.

## Podłączenie konta: krok po kroku

1. **Testnet (bez pieniędzy):** zaloguj się przez GitHub na https://testnet.binance.vision, wygeneruj klucz HMAC i wpisz go do `.env`.
2. W `config.yaml`: `live.enabled: true`, `live.testnet: true`.
3. W `.env`: `TRACKBOT_LIVE_CONFIRM=TAK`.
4. `python -m trackbot live`. Obserwuj kilka dni. Uwaga: ceny na testnecie bywają inne niż na prawdziwej giełdzie.
5. **Prawdziwe konto:** Binance → API Management → nowy klucz:
   - ✅ Enable Spot & Margin Trading
   - ❌ **Enable Withdrawals: NIGDY**
   - ✅ Restrict access to trusted IPs only, czyli IP serwera Oracle
6. `live.testnet: false`, małe `max_capital_usdt` (np. 50–100), restart.

## Dlaczego klucz API, a nie portfel krypto (MetaMask)?

| | Klucz API giełdy | Portfel on-chain (DEX) |
|---|---|---|
| Szybkość | 50–300 ms | sekundy (czas bloku) |
| Koszt | 0,1% | 0,3% puli + gas + MEV (front-running) |
| Bezpieczeństwo | bez prawa wypłaty klucz nie wyprowadzi środków | klucz prywatny na serwerze = pełny dostęp do środków |
| Order book / order flow | tak | nie |

## Zasady (przeczytaj przed włączeniem trybu live)

1. Minimum 2–4 tygodnie areny i testnetu. Bot musi mieć dodatni wynik **na walidacji i na żywo**, a nie tylko w treningu.
2. Zacznij od kwoty, której stratę zniesiesz bez problemu.
3. Nie zwiększaj limitów po serii zysków. To najczęstszy sposób na stratę wszystkiego.
4. Raz w tygodniu porównaj wyniki live z areną. Jeśli live wypada dużo gorzej, problemem są poślizg lub opóźnienie.
5. Dochody z krypto w Polsce podlegają podatkowi 19% (PIT-38). Baza SQLite ma pełną historię transakcji.
