#!/usr/bin/env python3
"""Query tool for the BatMUD proxy database."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

import asyncpg

DSN = os.environ.get(
    "BATPROXY_PG_DSN",
    "postgresql://batmud_remote:batmud2024remote@ugmac-mini:5432/batmud",
)


async def query(sql, *params):
    conn = await asyncpg.connect(DSN)
    try:
        rows = await conn.fetch(sql, *params)
        return rows
    finally:
        await conn.close()


async def show_rooms(area=None):
    if area:
        rows = await query(
            "SELECT id, shortdesc, area, indoors, exits FROM room WHERE area=$1 LIMIT 20",
            area,
        )
    else:
        rows = await query("SELECT DISTINCT area FROM room ORDER BY area")
    if not rows:
        print("No rooms found.")
        return
    if area:
        for r in rows:
            ind = "indoor" if r["indoors"] else "outdoor"
            print(f"{r['shortdesc'][:60]}")
            print(f"  ID: {r['id']}  Area: {r['area']}  {ind}")
            if r["exits"]:
                print(f"  Exits: {r['exits']}")
            print()
    else:
        print("Areas explored:")
        for r in rows:
            print(f"  {r['area']}")


async def show_mobs(area=None, aggressive=None):
    conditions = []
    params = []
    idx = 1
    if area:
        conditions.append(f"area=${idx}")
        params.append(area)
        idx += 1
    if aggressive is not None:
        conditions.append(f"aggressive=${idx}")
        params.append(aggressive)
        idx += 1
    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    sql = (
        f"SELECT room_id, area, name, aggressive, first_seen FROM mob {where} "
        f"ORDER BY first_seen DESC LIMIT 50"
    )
    rows = await query(sql, *params)
    if not rows:
        print("No mobs found.")
        return
    print(f"{'Name':<35} {'Area':<20} {'Aggr':>7}  First Seen")
    print("-" * 80)
    for r in rows:
        agg = "HOSTILE" if r["aggressive"] else "friendly"
        print(f"{r['name'][:34]:<35} {r['area'][:19]:<20} {agg:>7}  {r['first_seen']}")


async def show_exits():
    rows = await query(
        "SELECT e.direction, e.source, r1.shortdesc as src_name, "
        "r2.shortdesc as dst_name "
        "FROM exit e "
        "LEFT JOIN room r1 ON e.source=r1.id "
        "LEFT JOIN room r2 ON e.destination=r2.id "
        "ORDER BY e.source LIMIT 50"
    )
    if not rows:
        print("No exits found.")
        return
    for r in rows:
        print(f"{r['direction']:<12} {r['src_name'][:30]:<30} -> {r['dst_name'][:30]}")


async def show_stats():
    rooms = await query("SELECT COUNT(*) as n FROM room")
    exits = await query("SELECT COUNT(*) as n FROM exit")
    mobs = await query("SELECT COUNT(*) as n FROM mob")
    areas = await query("SELECT COUNT(DISTINCT area) as n FROM room")
    print(f"Rooms: {rooms[0]['n']}  Exits: {exits[0]['n']}  Mobs: {mobs[0]['n']}  Areas: {areas[0]['n']}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "stats"
    area = sys.argv[2] if len(sys.argv) > 2 else None

    if cmd == "stats":
        asyncio.run(show_stats())
    elif cmd == "rooms":
        asyncio.run(show_rooms(area))
    elif cmd == "mobs":
        asyncio.run(show_mobs(area))
    elif cmd == "hostile":
        asyncio.run(show_mobs(area, aggressive=True))
    elif cmd == "exits":
        asyncio.run(show_exits())
    else:
        print("Usage: query.py [stats|rooms|mobs|hostile|exits] [area]")
