"""Porta sonda: registra tutto cio' che il client invia (riconosce TLS e lo decifra)."""
import asyncio

from common import hexdump, log


async def _handle(reader, writer, name):
    peer = writer.get_extra_info("peername")
    first = await reader.read(1)
    if not first:
        writer.close()
        return
    if first == b"\x16":
        # ClientHello TLS: per ora lo segnaliamo soltanto.
        rest = first + await reader.read(4096)
        log(f"SONDA {name} {peer}: il client parla TLS\n{hexdump(rest[:128])}")
        writer.close()
        return
    data = first
    log(f"SONDA {name} {peer}: connessione in chiaro")
    try:
        while True:
            log(f"SONDA {name} dati ({len(data)}B)\n{hexdump(data[:1024])}")
            data = await asyncio.wait_for(reader.read(65536), 60)
            if not data:
                break
    except Exception as e:  # noqa: BLE001
        log(f"SONDA {name} fine: {e!r}")
    writer.close()


async def start_probe(port, name):
    srv = await asyncio.start_server(lambda r, w: _handle(r, w, name), "127.0.0.1", port)
    log(f"sonda {name} in ascolto su :{port}")
    return srv
