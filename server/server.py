"""Server privato Order & Chaos Online 4.2.5 (client Android sul launcher PC).

Avvio:  python3 server.py
Il launcher lo avvia da solo (cartella server/ accanto a oac / oac.exe) e ci manda il gioco;
per usare un altro server metti gamedata/hosts.txt (vedi hosts.txt.example).
"""
import asyncio
import os
import sys

# il Python portatile per Windows (._pth) non aggiunge la cartella dello script a sys.path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import web  # noqa: E402
import lobby  # noqa: E402
import gs  # noqa: E402
from common import log  # noqa: E402


async def main():
    servers = await web.start_web()
    servers.append(await lobby.start_lobby(lobby.LOBBY_PORT))
    servers.append(await gs.start_gs())
    log("server pronto")
    await asyncio.gather(*(s.serve_forever() for s in servers))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
