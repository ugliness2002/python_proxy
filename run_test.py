# Run this in PowerShell:
#   C:\Users\zmy\Desktop\code\batproxy\.venv\Scripts\python.exe C:\Users\zmy\Desktop\code\batproxy\run_test.py
#
# This starts the proxy AND a test client in the same process.
# If you see the BatMUD login screen, the proxy works.

import asyncio
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))
os.environ["BATPROXY_PG_DSN"] = os.environ.get(
    "BATPROXY_PG_DSN",
    "postgresql://batmud_remote:batmud2024remote@ugmac-mini:5432/batmud",
)

from db import Database, NoopDatabase
from proxy import ProxyHandlers, ProxyState
from protocol import BCProtocolParser


async def proxy_handle_client(cr, cw, db):
    mud_reader, mud_writer = await asyncio.open_connection("batmud.bat.org", 23)
    print("[PROXY] Connected to BatMUD")

    parser = BCProtocolParser()
    state = ProxyState(db)
    handlers = ProxyHandlers(state)
    parser.on_text = handlers.on_text
    parser.on_tag_text = handlers.on_tag_text
    parser.on_arg_end = handlers.on_arg_end
    parser.on_open = handlers.on_open
    parser.on_close = handlers.on_close
    parser.on_prompt = handlers.on_prompt
    parser.on_telnet_command = handlers.on_telnet_command

    async def m2c():
        while True:
            data = await mud_reader.read(4096)
            if not data:
                break
            parser.feed(data)
            if state.obuf:
                cw.write(state.obuf)
                await cw.drain()
                state.clear_output()
        cw.close()

    async def c2m():
        while True:
            data = await cr.read(4096)
            if not data:
                break
            mud_writer.write(data)
            await mud_writer.drain()
        mud_writer.close()

    await asyncio.gather(m2c(), c2m())


async def test_client():
    """Connect to proxy and verify data flows."""
    await asyncio.sleep(0.5)
    try:
        r, w = await asyncio.open_connection("127.0.0.1", 1234)
        print("\n[TEST] Connected to proxy. Waiting for BatMUD banner...")
        data = await asyncio.wait_for(r.read(5000), timeout=10)
        print(f"[TEST] Received {len(data)} bytes from BatMUD:\n")
        # Print first portion to verify
        text = data.decode("latin-1", errors="replace")
        print(text[:800])
        print("\n=== PROXY IS WORKING ===")
        print("Use Mudlet/PuTTY to connect to 127.0.0.1:1234")
        print("Or use mudclient.py for a terminal-based client")
        w.close()
    except ConnectionRefusedError:
        print("\n[TEST] FAILED: Connection refused - proxy may have crashed")
    except Exception as e:
        print(f"\n[TEST] FAILED: {e}")


async def main():
    db = Database()
    try:
        await db.init(os.environ["BATPROXY_PG_DSN"])
        print("[PROXY] PostgreSQL connected")
    except Exception as e:
        print(f"[PROXY] PostgreSQL unavailable ({e}), running without DB storage")
        db = NoopDatabase()

    server = await asyncio.start_server(
        lambda r, w: proxy_handle_client(r, w, db),
        "0.0.0.0",
        1234,
    )
    print("[PROXY] Listening on 0.0.0.0:1234")
    print("[PROXY] Press Ctrl+C to stop\n")

    # Run test client in background
    asyncio.create_task(test_client())

    try:
        async with server:
            await server.serve_forever()
    except asyncio.CancelledError:
        pass


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[PROXY] Stopped.")
