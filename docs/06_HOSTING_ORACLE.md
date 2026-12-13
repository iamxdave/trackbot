# 06. Darmowy hosting 24/7: Oracle Cloud Always Free

## Dlaczego Oracle

| Opcja | 24/7 + WebSocket | Koszt | Uwagi |
|---|---|---|---|
| **Oracle Cloud Always Free** | ✅ | 0 zł na zawsze | do 4 rdzeni ARM i 24 GB RAM; karta tylko do weryfikacji |
| Google Cloud e2-micro | ✅ | 0 zł | tylko regiony USA (większe opóźnienie do Binance), 1 GB RAM |
| Render / Railway / Fly.io (darmowe) | ❌ | – | usypiają aplikację lub mają limity godzin |
| GitHub Actions | ❌ | – | tylko zadania cykliczne, bez stałego połączenia |
| Własny PC / Raspberry Pi | ✅ | prąd | musi być stale włączony |

## Krok po kroku

1. Załóż konto na https://www.oracle.com/cloud/free/. **Region domowy: Germany Central (Frankfurt)**, najbliżej serwerów Binance w Europie (regionu nie da się później zmienić).
2. Compute → Instances → Create instance:
   - Image: **Ubuntu 24.04**
   - Shape: **VM.Standard.A1.Flex** (Ampere ARM), 2 OCPU i 12 GB RAM wystarczą. Jeśli pojawi się błąd „Out of capacity”, spróbuj ponownie później albo wybierz VM.Standard.E2.1.Micro.
   - Zapisz klucz SSH.
3. Połącz się: `ssh -i klucz.key ubuntu@IP_SERWERA`
4. Skopiuj projekt (z Windowsa, w PowerShell):
   ```powershell
   scp -i klucz.key -r $HOME\Desktop\trackbot\trackbot $HOME\Desktop\trackbot\config $HOME\Desktop\trackbot\scripts `
       $HOME\Desktop\trackbot\Dockerfile $HOME\Desktop\trackbot\docker-compose.yml $HOME\Desktop\trackbot\requirements.txt `
       $HOME\Desktop\trackbot\.env.example ubuntu@IP_SERWERA:~/trackbot/
   ```
   Wygodniej: wrzuć projekt do **prywatnego** repozytorium na GitHubie i zrób `git clone` na serwerze (plik `.env` nie trafi do repo, bo jest w `.gitignore`).
5. Na serwerze:
   ```bash
   cd ~/trackbot
   bash scripts/oracle_setup.sh
   nano .env                          # uzupełnij (Telegram, opcjonalnie DASHBOARD_TOKEN)
   ```
6. Nauka na serwerze (jednorazowo, potem co 1–2 tygodnie):
   ```bash
   sudo docker compose run --rm arena python -m trackbot download --days 90
   sudo docker compose run --rm arena python -m trackbot evolve
   sudo docker compose up -d arena
   ```
7. Panel: na swoim komputerze `ssh -i klucz.key -L 8080:127.0.0.1:8080 ubuntu@IP_SERWERA`, a potem http://localhost:8080. Panel nie jest wystawiony do internetu, więc nie trzeba otwierać portów.

## Tryb live na serwerze

```bash
mkdir -p data/live && cp data/population.json data/live/   # którego bota puszczasz na prawdziwe pieniądze
nano config/config.yaml   # live.enabled: true, testnet: true/false, max_capital_usdt
nano .env                 # klucze + TRACKBOT_LIVE_CONFIRM=TAK
sudo docker compose --profile live up -d live
```

Panel live: tunel na port 8081. Kill switch: `touch data/live/STOP`.

## Utrzymanie

| Co | Komenda |
|---|---|
| logi | `sudo docker compose logs -f arena` |
| restart | `sudo docker compose restart arena` |
| aktualizacja kodu | `git pull && sudo docker compose up -d --build` |
| backup | `tar czf backup.tgz data/` |

Oracle może wyłączyć **bezczynne** darmowe instancje (bardzo niskie zużycie CPU przez 7 dni). Bot z WebSocketami zwykle nie spada poniżej progu. Dla pewności możesz w ustawieniach konta przejść na Pay As You Go: zasoby Always Free nadal są darmowe, a instancja nie zostanie odebrana.
