#!/usr/bin/env python3
"""
BatMUD TCP proxy.
Listens for a MUD client connection, connects to BatMUD, and relays traffic.
Enables BatClient-mode and processes BatClient protocol messages.
Stores room/mob/exit data in PostgreSQL via asyncpg.
"""

import asyncio
import logging
import signal

import config
import db as db_mod
from protocol import BCProtocolParser
from proxy import ProxyHandlers, ProxyState

logger = logging.getLogger(__name__)


async def handle_client(
    client_reader: asyncio.StreamReader,
    client_writer: asyncio.StreamWriter,
    db: db_mod.Database,
):
    mud_reader = None
    mud_writer = None

    try:
        mud_reader, mud_writer = await asyncio.open_connection(
            config.Config.MUD_HOST, config.Config.MUD_PORT,
        )
    except Exception as e:
        logger.error("Failed to connect to BatMUD: %s", e)
        client_writer.close()
        return

    logger.info("Connected to BatMUD at %s:%d", config.Config.MUD_HOST, config.Config.MUD_PORT)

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

    async def mud_to_client():
        try:
            while True:
                data = await mud_reader.read(4096)
                if not data:
                    break
                parser.feed(data)
                if state.obuf:
                    client_writer.write(state.obuf)
                    await client_writer.drain()
                    state.clear_output()
        except (ConnectionResetError, BrokenPipeError, asyncio.IncompleteReadError):
            pass
        except Exception:
            logger.exception("mud_to_client error")
        finally:
            client_writer.close()
            try:
                await client_writer.wait_closed()
            except Exception:
                pass

    async def inject(text: str):
        """Send text to client output (without parsing)."""
        client_writer.write(text.encode("utf-8", errors="replace"))
        client_writer.write(b"\r\n")
        await client_writer.drain()

    def _box(width: int = 60) -> str:
        return "+" + "-" * (width - 2) + "+"

    def _row(*cols, widths=None):
        if not widths:
            return "| " + " | ".join(str(c) for c in cols) + " |"
        parts = []
        for c, w in zip(cols, widths):
            s = str(c)
            if len(s) > w:
                s = s[:w - 2] + ".." if w > 2 else s[:w]
            else:
                s = s + " " * (w - len(s))
            parts.append(s)
        return "| " + " | ".join(parts) + " |"

    def _title(text: str, width: int = 60) -> str:
        inner = width - 4
        text = text[:inner]
        return "|  " + text + " " * (inner - len(text)) + " |"

    SIZE_KW = [
        ("tiny", ["tiny", "small", "little", "baby", "infant"]),
        ("small", ["small", "little", "young", "cute little"]),
        ("medium", ["adult", "full-grown", "mature"]),
        ("large", ["large", "big", "huge", "giant", "enormous", "massive", "great"]),
        ("huge", ["huge", "giant", "enormous", "massive", "gigantic", "colossal"]),
    ]

    def _guess_size(name: str) -> str:
        lower = name.lower()
        for label, keywords in reversed(SIZE_KW):
            for kw in keywords:
                if kw in lower:
                    return label
        return "-"

    async def handle_command(line: str) -> bool:
        """Handle a slash command. Returns True if handled, False if not."""
        parts = line.split(maxsplit=1)
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""

        if cmd == "/help" or cmd == "/?":
            w = 62
            await inject(_box(w))
            await inject(_title("BatMUD Proxy - Slash Commands", w))
            await inject(_box(w))
            await inject("|  /mob [keyword]  search mobs by name, no arg=current room  |")
            await inject("|  /hostile        hostile mobs in current room               |")
            await inject("|  /room [keyword] search rooms, no arg=current room details   |")
            await inject("|  /syntax [text]  set or view syntax for current room         |")
            await inject("|  /stats          database statistics                       |")
            await inject("|  /help           this help                                 |")
            await inject(_box(w))
            return True

        if cmd == "/stats":
            try:
                s = await db.query_stats()
                w = 62
                await inject(_box(w))
                await inject(_row("Rooms", "Exits", "Mobs", "Areas", widths=[13, 13, 13, 13]))
                await inject(_box(w))
                await inject(_row(s["rooms"], s["exits"], s["mobs"], s["areas"], widths=[13, 13, 13, 13]))
                await inject(_box(w))
            except Exception as e:
                await inject(f"Error: {e}")
            return True

        if cmd == "/mobs" or cmd == "/mob":
            try:
                if arg:
                    rows = await db.query_mobs_by_name(arg)
                    title = f"Mobs matching '{arg}'"
                elif state.room:
                    rows = await db.query_mobs_current_room(state.room.id)
                    title = f"Mobs in {state.room.area}"
                else:
                    await inject("Not in a known room. Use /mob <keyword>")
                    return True
                if not rows:
                    await inject("No mobs found.")
                    return True

                w = 86
                await inject(_box(w))
                await inject(_title(title, w))
                await inject(_box(w))
                await inject(_row("Name", "Area", "Room", "Size", "Aggr",
                                  widths=[26, 16, 18, 8, 6]))
                await inject(_box(w))
                for r in rows:
                    name = r["name"][:25]
                    area = (r.get("area") or "?")[:15]
                    room = (r.get("room_desc") or "?")[:17]
                    size = _guess_size(r["name"])
                    aggr = "yes" if r["aggressive"] else "no"
                    await inject(_row(name, area, room, size, aggr,
                                      widths=[26, 16, 18, 8, 6]))
                await inject(_box(w))
            except Exception as e:
                await inject(f"Error: {e}")
            return True

        if cmd == "/hostile":
            try:
                if not state.room:
                    await inject("Not in a known room.")
                    return True
                rows = await db.query(
                    "SELECT name, first_seen FROM mob WHERE room_id=$1 AND aggressive=true "
                    "ORDER BY first_seen DESC LIMIT 20",
                    state.room.id,
                )
                if not rows:
                    await inject("No hostile mobs in current room.")
                    return True
                w = 62
                await inject(_box(w))
                await inject(_title(f"Hostile mobs in {state.room.area}", w))
                await inject(_box(w))
                for r in rows:
                    ts = str(r["first_seen"])[:19]
                    await inject(_row(r['name'][:40], ts[:19], widths=[42, 16]))
                await inject(_box(w))
            except Exception as e:
                await inject(f"Error: {e}")
            return True

        if cmd == "/rooms" or cmd == "/room":
            try:
                if arg:
                    rows = await db.query_rooms_by_name(arg)
                    title = f"Rooms matching '{arg}'"
                elif cmd == "/room" and state.room:
                    r = state.room
                    w = 86
                    await inject(_box(w))
                    await inject(_title("Current Room", w))
                    await inject(_box(w))
                    await inject(_row("Short name", "Area", "Exits", "Syntax",
                                      widths=[30, 18, 24, 8]))
                    await inject(_box(w))
                    await inject(_row(
                        r.shortdesc[:29],
                        r.area[:17],
                        (r.exits or "none")[:23],
                        (r.syntax or "")[:7],
                        widths=[30, 18, 24, 8],
                    ))
                    await inject(_box(w))
                    await inject(_row("Long:", r.longdesc, widths=[10, w - 16]))
                    await inject(_box(w))
                    rows = await db.query_mobs_current_room(r.id)
                    if rows:
                        await inject(_title("Mobs seen here", w))
                        for row in rows:
                            agg = "!" if row["aggressive"] else " "
                            await inject(_row(f"[{agg}] {row['name'][:72]}", widths=[w - 4]))
                        await inject(_box(w))
                    return True
                else:
                    rows = await db.query_rooms_by_area()
                    title = "Areas explored"
                if not rows:
                    await inject("No rooms found.")
                    return True
                if arg:
                    w = 86
                    await inject(_box(w))
                    await inject(_title(title, w))
                    await inject(_box(w))
                    await inject(_row("Short name", "Area", "Exits", "Syntax",
                                      widths=[30, 18, 24, 8]))
                    await inject(_box(w))
                    for r in rows:
                        await inject(_row(
                            (r["shortdesc"] or "")[:29],
                            (r["area"] or "")[:17],
                            (r["exits"] or "")[:23],
                            (r.get("syntax", "") or "")[:7],
                            widths=[30, 18, 24, 8],
                        ))
                    await inject(_box(w))
                else:
                    w = 78
                    await inject(_title(title, w))
                    for r in rows:
                        await inject(_row(r["area"], widths=[w - 4]))
                    await inject(_box(w))
            except Exception as e:
                await inject(f"Error: {e}")
            return True

        if cmd == "/stats":
            try:
                s = await db.query_stats()
                await inject(f"Rooms: {s['rooms']}  Exits: {s['exits']}  Mobs: {s['mobs']}  Areas: {s['areas']}")
            except Exception as e:
                await inject(f"Error: {e}")
            return True

        if cmd == "/mobs" or cmd == "/mob":
            try:
                if arg:
                    rows = await db.query_mobs_by_name(arg)
                elif state.room:
                    rows = await db.query_mobs_current_room(state.room.id)
                else:
                    await inject("Not in a known room. Use /mob <keyword>")
                    return True
                if not rows:
                    await inject("No mobs found.")
                else:
                    await inject(f"{'Name':<40}{'Area':<22}{'Aggr':>8}")
                    await inject("-" * 70)
                    for r in rows:
                        agg = "HOSTILE" if r["aggressive"] else "friendly"
                        area = r.get("area", "") or ""
                        await inject(f"{r['name'][:39]:<40}{area[:21]:<22}{agg:>8}")
            except Exception as e:
                await inject(f"Error: {e}")
            return True

        if cmd == "/hostile":
            try:
                if not state.room:
                    await inject("Not in a known room.")
                    return True
                rows = await db.query(
                    "SELECT name FROM mob WHERE room_id=$1 AND aggressive=true "
                    "ORDER BY first_seen DESC LIMIT 20",
                    state.room.id,
                )
                if not rows:
                    await inject("No hostile mobs in current room.")
                else:
                    await inject("Hostile mobs in this room:")
                    for r in rows:
                        await inject(f"  {r['name'][:50]}")
            except Exception as e:
                await inject(f"Error: {e}")
            return True

        if cmd == "/rooms" or cmd == "/room":
            try:
                if arg:
                    rows = await db.query_rooms_by_name(arg)
                    if not rows:
                        await inject("No rooms found.")
                    else:
                        for r in rows:
                            ind = "indoor" if r["indoors"] else "outdoor"
                            await inject(f"[{r['area']}] {r['shortdesc'][:55]} ({ind})")
                else:
                    if cmd == "/room" and state.room:
                        r = state.room
                        await inject(f"Area: {r.area}")
                        await inject(f"ID: {r.id}")
                        await inject(f"Desc: {r.shortdesc}")
                        await inject(f"Indoors: {'yes' if r.indoors else 'no'}")
                        await inject(f"Exits: {r.exits or 'none'}")
                        rows = await db.query_mobs_current_room(r.id)
                        if rows:
                            await inject("Mobs seen here:")
                            for row in rows:
                                agg = "!" if row["aggressive"] else " "
                                await inject(f"  [{agg}] {row['name'][:55]}")
                    else:
                        rows = await db.query_rooms_by_area()
                        if not rows:
                            await inject("No rooms found.")
                        else:
                            await inject("Areas explored:")
                            for r in rows:
                                await inject(f"  {r['area']}")
            except Exception as e:
                await inject(f"Error: {e}")
            return True

        if cmd == "/syntax":
            try:
                if not state.room:
                    await inject("Not in a known room.")
                    return True
                if not arg:
                    await inject(f"Syntax for this room: {state.room.syntax or '(none)'}")
                    return True
                state.room.syntax = arg
                await db.set_room_syntax(state.room.id, arg)
                await inject(f"Syntax set: {arg}")
            except Exception as e:
                await inject(f"Error: {e}")
            return True

        return False

    async def client_to_mud():
        try:
            buf = b""
            while True:
                data = await client_reader.read(4096)
                if not data:
                    break
                buf += data
                # Process complete lines
                while b"\n" in buf:
                    line_bytes, buf = buf.split(b"\n", 1)
                    line = line_bytes.decode("utf-8", errors="replace").rstrip("\r")
                    if line.startswith("/"):
                        await handle_command(line)
                    else:
                        mud_writer.write(line_bytes + b"\n")
                        await mud_writer.drain()
                # If buffer has incomplete line, check if it starts with /
                # to avoid splitting a slash command across reads
                if buf and not buf.startswith(b"/"):
                    mud_writer.write(buf)
                    await mud_writer.drain()
                    buf = b""
        except (ConnectionResetError, BrokenPipeError, asyncio.IncompleteReadError):
            pass
        except Exception:
            logger.exception("client_to_mud error")
        finally:
            mud_writer.close()
            try:
                await mud_writer.wait_closed()
            except Exception:
                pass

    await asyncio.gather(mud_to_client(), client_to_mud())


def main():
    logging.basicConfig(
        level=getattr(logging, config.Config.LOG_LEVEL, logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    database = db_mod.Database()

    async def run():
        nonlocal database
        try:
            await database.init(config.Config.PG_DSN)
            logger.info("Connected to PostgreSQL")
        except Exception as e:
            logger.warning("PostgreSQL not available (%s), running without DB", e)
            database = db_mod.NoopDatabase()

        async def on_connect(cr, cw):
            await handle_client(cr, cw, database)

        server = await asyncio.start_server(
            on_connect,
            config.Config.LISTEN_HOST,
            config.Config.LISTEN_PORT,
        )

        addr = server.sockets[0].getsockname() if server.sockets else ("?", config.Config.LISTEN_PORT)
        logger.info("Listening on %s:%d", addr[0], addr[1])

        async def shutdown():
            logger.info("Shutting down...")
            server.close()
            await server.wait_closed()
            await database.close()

        loop = asyncio.get_event_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, lambda: asyncio.ensure_future(shutdown()))
            except NotImplementedError:
                pass

        try:
            async with server:
                await server.serve_forever()
        except asyncio.CancelledError:
            pass
        finally:
            await database.close()

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
