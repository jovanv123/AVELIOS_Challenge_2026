# launch/

Start the app with one command. Run these from anywhere; each script changes to the repo root itself.

| macOS / Linux | Windows (cmd or PowerShell) | What |
|---|---|---|
| `launch/run.sh game` | `launch\run game` | Normal daily game → http://127.0.0.1:8000 |
| `launch/run.sh showcase` | `launch\run showcase` | Demo mode with the **Under the hood** panel |
| `launch/run.sh android [--wifi] [--showcase]` | `launch\run android [-Wifi] [-Showcase]` | Phone-sized preview, a phone on USB (`adb reverse`) or a phone on Wi-Fi (HTTPS, self-signed) |
| `PORT=8010 launch/run.sh game` | `launch\run game -Port 8010` | Another port |

```
launch/
├── run.sh / run.cmd        entry points (pick a mode)
├── game.sh / .ps1          normal game
├── showcase.sh / .ps1      demo mode
├── android.sh / .ps1       phone preview / USB / Wi-Fi
└── common.ps1              shared helpers for the Windows scripts
```

The scripts expect a `.venv` in the repo root and a `.env` file. They refuse to start when the port is
busy, and they open the browser once the server answers `/api/health`.

`android --wifi` exposes the server, and with it your API key's budget, to everyone on that network.
Use it only on a trusted network. On Windows it needs `openssl` (comes with Git for Windows).
