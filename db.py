import asyncio
import logging

logger = logging.getLogger(__name__)


class NoopDatabase:
    """Database stub that discards all operations (for testing without PG)."""

    async def init(self, dsn: str = ""):
        pass

    async def close(self):
        pass

    def add_room(self, room):
        pass

    def add_exit(self, src_id, dest_id, direction):
        pass

    def add_mob(self, mob):
        pass

    async def set_room_syntax(self, room_id, syntax):
        pass

    async def query(self, sql, *params):
        return []

    async def query_mobs_current_room(self, room_id):
        return []

    async def query_mobs_by_area(self, area):
        return []

    async def query_mobs_by_name(self, keyword, limit=50):
        return []

    async def query_rooms_by_area(self, area=None):
        return []

    async def query_rooms_by_name(self, keyword, limit=30):
        return []

    async def query_stats(self):
        return {"rooms": 0, "exits": 0, "mobs": 0, "areas": 0}


try:
    import asyncpg

    class Database(NoopDatabase):
        def __init__(self):
            self.pool: asyncpg.Pool | None = None
            self._queue: asyncio.Queue | None = None
            self._worker_task: asyncio.Task | None = None

        async def init(self, dsn: str):
            self.pool = await asyncpg.create_pool(dsn=dsn)
            self._queue = asyncio.Queue()
            self._worker_task = asyncio.create_task(self._worker())

        async def close(self):
            if self._worker_task:
                self._worker_task.cancel()
                try:
                    await self._worker_task
                except asyncio.CancelledError:
                    pass
            if self.pool:
                await self.pool.close()

        async def _worker(self):
            while True:
                op, args = await self._queue.get()
                try:
                    await op(*args)
                except Exception as e:
                    logger.error("db %s: %s", op.__name__, e)
                self._queue.task_done()

        def enqueue(self, op, *args):
            if self._queue is not None:
                self._queue.put_nowait((op, args))

        async def _do_add_room(self, room_id, shortdesc, longdesc, area, exits, indoors):
            async with self.pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO room(id, shortdesc, longdesc, area, exits, indoors) "
                    "VALUES($1, $2, $3, $4, $5, $6) "
                    "ON CONFLICT(id) DO UPDATE SET "
                    "shortdesc=EXCLUDED.shortdesc, longdesc=EXCLUDED.longdesc, "
                    "exits=EXCLUDED.exits, indoors=EXCLUDED.indoors",
                    room_id, shortdesc, longdesc, area, exits, indoors,
                )

        async def _do_add_exit(self, direction, source, destination):
            async with self.pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO exit(direction, source, destination) "
                    "VALUES($1, $2, $3) "
                    "ON CONFLICT(direction, source, destination) DO NOTHING",
                    direction, source, destination,
                )

        async def _do_add_mob(self, room_id, area, name, aggressive):
            async with self.pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO mob(room_id, area, name, aggressive) "
                    "VALUES($1, $2, $3, $4) "
                    "ON CONFLICT(room_id, name) DO NOTHING",
                    room_id, area, name, aggressive,
                )

        async def set_room_syntax(self, room_id, syntax):
            try:
                async with self.pool.acquire() as conn:
                    await conn.execute(
                        "UPDATE room SET syntax=$2 WHERE id=$1",
                        room_id, syntax,
                    )
            except Exception as e:
                logger.warning("set_room_syntax failed (column may not exist): %s", e)

        def add_room(self, room):
            self.enqueue(
                self._do_add_room,
                room.id, room.shortdesc, room.longdesc, room.area,
                room.exits, room.indoors,
            )

        def add_exit(self, src_id, dest_id, direction):
            self.enqueue(self._do_add_exit, direction, src_id, dest_id)

        def add_mob(self, mob):
            self.enqueue(self._do_add_mob, mob.room_id, mob.area, mob.name, mob.aggressive)

        async def query(self, sql, *params):
            async with self.pool.acquire() as conn:
                return await conn.fetch(sql, *params)

        async def query_mobs_current_room(self, room_id):
            return await self.query(
                "SELECT name, aggressive, first_seen FROM mob "
                "WHERE room_id=$1 ORDER BY aggressive DESC, first_seen DESC LIMIT 30",
                room_id,
            )

        async def query_mobs_by_area(self, area):
            return await self.query(
                "SELECT name, aggressive, first_seen FROM mob "
                "WHERE area=$1 ORDER BY first_seen DESC LIMIT 40",
                area,
            )

        async def query_mobs_by_name(self, keyword, limit=50):
            return await self.query(
                "SELECT m.name, COALESCE(m.area, '?') as area, m.aggressive, "
                "COALESCE(r.shortdesc, '?') as room_desc "
                "FROM mob m LEFT JOIN room r ON m.room_id=r.id "
                "WHERE m.name ILIKE $1 "
                "ORDER BY m.first_seen DESC LIMIT $2",
                "%" + keyword + "%", limit,
            )

        async def query_rooms_by_area(self, area=None):
            if area:
                return await self.query(
                    "SELECT id, shortdesc, area, indoors, exits FROM room "
                    "WHERE area=$1 LIMIT 30", area,
                )
            return await self.query(
                "SELECT DISTINCT area FROM room ORDER BY area LIMIT 30"
            )

        async def query_rooms_by_name(self, keyword, limit=30):
            try:
                return await self.query(
                    "SELECT id, shortdesc, longdesc, area, indoors, exits, "
                    "COALESCE(syntax, '') as syntax FROM room "
                    "WHERE shortdesc ILIKE $1 OR area ILIKE $1 OR longdesc ILIKE $1 "
                    "ORDER BY area LIMIT $2",
                    "%" + keyword + "%", limit,
                )
            except Exception:
                return await self.query(
                    "SELECT id, shortdesc, longdesc, area, indoors, exits FROM room "
                    "WHERE shortdesc ILIKE $1 OR area ILIKE $1 OR longdesc ILIKE $1 "
                    "ORDER BY area LIMIT $2",
                    "%" + keyword + "%", limit,
                )

        async def query_stats(self):
            rooms = await self.query("SELECT COUNT(*) as n FROM room")
            exits = await self.query("SELECT COUNT(*) as n FROM exit")
            mobs = await self.query("SELECT COUNT(*) as n FROM mob")
            areas = await self.query("SELECT COUNT(DISTINCT area) as n FROM room")
            return {
                "rooms": rooms[0]["n"],
                "exits": exits[0]["n"],
                "mobs": mobs[0]["n"],
                "areas": areas[0]["n"],
            }

except ImportError:
    Database = NoopDatabase
