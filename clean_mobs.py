"""Clean false positive mobs from database."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import asyncpg

DSN = os.environ.get(
    "BATPROXY_PG_DSN",
    "postgresql://batmud_remote:batmud2024remote@ugmac-mini:5432/batmud",
)


async def clean():
    conn = await asyncpg.connect(DSN)
    before = await conn.fetchval("SELECT count(*) FROM mob")

    # Numeric-only (damage numbers)
    await conn.execute("DELETE FROM mob WHERE name ~ '^-?[0-9]+$'")
    # Combat messages
    await conn.execute("DELETE FROM mob WHERE name LIKE 'You %'")
    await conn.execute("DELETE FROM mob WHERE name LIKE 'you %'")
    await conn.execute("DELETE FROM mob WHERE name LIKE 'You die%'")
    await conn.execute("DELETE FROM mob WHERE name LIKE 'You lose%'")
    # Combat fragments
    combat = [
        "cast the spell", "the spell with", "skillfully cast",
        "with haste.", "interrupt",
        "lose your concentration", "feel unearthly",
    ]
    for kw in combat:
        await conn.execute(
            "DELETE FROM mob WHERE lower(name) LIKE $1", "%" + kw + "%"
        )
    # Truncated starts
    await conn.execute("DELETE FROM mob WHERE name LIKE 'ast %'")
    await conn.execute("DELETE FROM mob WHERE name LIKE 'llfully %'")
    await conn.execute("DELETE FROM mob WHERE name LIKE 'uilder %'")
    await conn.execute("DELETE FROM mob WHERE name LIKE 'ecker %'")
    # Short garbage
    await conn.execute("DELETE FROM mob WHERE length(name) < 3")

    after = await conn.fetchval("SELECT count(*) FROM mob")
    print(f"Cleaned: {before} -> {after} mobs ({before - after} removed)")
    await conn.close()


if __name__ == "__main__":
    asyncio.run(clean())
