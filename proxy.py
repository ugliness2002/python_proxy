import collections
import logging

from db import Database
from mob import Mob
from room import Room, room_parse

logger = logging.getLogger(__name__)

GA_COMMAND = b"\xff\xf9"

MARKER = "\u2234".encode()


def _hex6_to_rgb(hex6: str):
    return (
        (int(hex6[:2], 16) if len(hex6) >= 2 else 0),
        (int(hex6[2:4], 16) if len(hex6) >= 4 else 0),
        (int(hex6[4:6], 16) if len(hex6) >= 6 else 0),
    )


COMBAT_FRAGMENTS = frozenset([
    "cast the spell", "the spell with", "skillfully cast",
    "skillfully c", "with haste.", "with greater haste",
    "interrupt", "lose your concentration", "feel unearthly",
    "hasten your casting", "You die", "die!", "You lose",
])

MOB_START_PATTERNS = frozenset([
    "a ", "an ", "the ", "some ", "A ", "An ", "The ", "Some ",
])


def _is_valid_mob_name(name: str) -> bool:
    """Filter out false positives from mob detection."""
    name = name.strip()

    # Too short
    if len(name) < 3:
        return False

    # Numeric only (damage values like -207, 301)
    if name.lstrip("-").isdigit():
        return False

    # Combat messages
    if name.startswith("You ") or name.startswith("you "):
        return False

    name_lower = name.lower()

    # Combat fragments
    for frag in COMBAT_FRAGMENTS:
        if frag in name_lower:
            return False

    # Single letters / obvious garbage
    if len(name) <= 2:
        return False

    # Lines that look like truncated combat messages (end mid-word)
    # e.g. "ast the spell with haste." starts mid-word
    if name_lower.startswith(("ast ", "llfully ", "uilder ", "ecker ")):
        return False

    return True


class ProxyState:
    __slots__ = (
        "obuf", "tmpbuf", "argstr", "room", "db", "room_text",
        "collecting_mobs", "pending_mobs", "in_mob_zone", "current_color",
        "mob_text_buf",
    )

    def __init__(self, db: Database):
        self.obuf = bytearray()
        self.tmpbuf = bytearray()
        self.argstr = None
        self.room = None
        self.db = db
        self.room_text = bytearray()
        self.collecting_mobs = False
        self.pending_mobs = collections.deque()
        self.in_mob_zone = False
        self.current_color = -1
        self.mob_text_buf = bytearray()

    def output(self) -> bytearray:
        return self.obuf

    def clear_output(self):
        self.obuf.clear()

    def add_pending_mob(self, name: str, aggressive: bool):
        self.pending_mobs.append((name, aggressive))

    def store_mobs_for_room(self, room: Room):
        if not room:
            return
        while self.pending_mobs:
            name, aggressive = self.pending_mobs.popleft()
            mob = Mob(room_id=room.id, area=room.area, name=name, aggressive=aggressive)
            self.db.add_mob(mob)
        self.in_mob_zone = False
        self.current_color = -1
        self.mob_text_buf.clear()

    def clear_pending_mobs(self):
        self.pending_mobs.clear()


class ProxyHandlers:
    def __init__(self, st: ProxyState):
        self.st = st

    def on_open(self, parser):
        st = self.st
        if parser.tag and (st.tmpbuf or st.argstr):
            self.on_close(parser)

    def on_prompt(self, parser):
        st = self.st
        if st.tmpbuf:
            st.obuf.extend(st.tmpbuf)
            st.tmpbuf.clear()
        parser.on_telnet_command(parser, GA_COMMAND)

    def on_close(self, parser):
        if not parser.tag:
            return
        st = self.st
        tmpstr = bytes(st.tmpbuf).decode("latin-1", errors="replace")
        defer = False
        code = parser.tag.code

        if code in (5, 6):
            pass
        elif code == 10:
            skip_output = False
            if st.argstr:
                if st.argstr == "spec_prompt":
                    defer = True
                    skip_output = True
                elif st.argstr == "spec_map":
                    if tmpstr == "NoMapSupport":
                        skip_output = True
                elif st.argstr != "spec_news":
                    st.obuf.extend(st.argstr.encode("latin-1"))
                    st.obuf.extend(b": ")
            if not skip_output:
                st.obuf.extend(st.tmpbuf)
        elif code == 11:
            pass
        elif code in (20, 21):
            if st.argstr:
                try:
                    r, g, b = _hex6_to_rgb(st.argstr)
                except ValueError:
                    logger.warning("color sscanf '%s'", st.argstr)
                else:
                    is_fg = code == 20
                    esc = f"\033[{38 if is_fg else 48};2;{r};{g};{b}m"
                    st.obuf.extend(esc.encode())
                    st.obuf.extend(st.tmpbuf)
                    st.obuf.extend(b"\033[0m")
        elif code in (22, 23, 24, 25, 31):
            st.obuf.extend(st.tmpbuf)
        elif code == 40:
            st.obuf.extend(MARKER + b"cast_cancelled\n")
        elif code == 41:
            st.obuf.extend(MARKER + b"cast ")
            st.obuf.extend(st.tmpbuf)
            st.obuf.extend(b"\n")
        elif code == 42:
            st.obuf.extend(MARKER + b"use ")
            st.obuf.extend(st.tmpbuf)
            st.obuf.extend(b"\n")
        elif code in (50, 51, 52, 53, 54, 56, 60, 61, 62, 63, 64, 70):
            pass
        elif code == 99:
            if tmpstr.startswith("BAT_MAPPER;;"):
                mappermsg = tmpstr[len("BAT_MAPPER;;"):]
                msg = None
                new = None
                if mappermsg == "REALM_MAP":
                    area_name = st.room.area if st.room else "(unknown)"
                    msg = f"Exited to map from {area_name}.\n"
                elif mappermsg.startswith("ROOM_UNKNOWN;;"):
                    if st.room:
                        st.store_mobs_for_room(st.room)
                else:
                    new = room_parse(mappermsg)
                    if not new:
                        logger.warning("failed to allocate new room: %s", mappermsg)
                    else:
                        if st.room:
                            st.store_mobs_for_room(st.room)
                        st.db.add_room(new)
                        if not st.room or st.room.area != new.area:
                            msg = f"Entered area {new.area} with direction {new.direction}\n"
                        else:
                            st.db.add_exit(st.room.id, new.id, new.direction)

                st.room_text.clear()
                st.room = new
                if msg:
                    st.obuf.extend(msg.encode())
        else:
            st.obuf.extend(MARKER)
            st.obuf.extend(f"unknown tag {parser.tag.code} {tmpstr}\n".encode())

        st.argstr = None
        if not defer:
            st.tmpbuf.clear()

    def on_tag_text(self, parser, buf, length=None):
        st = self.st
        st.tmpbuf.extend(buf if length is None else buf[:length])

    def on_arg_end(self, parser):
        st = self.st
        st.argstr = bytes(st.tmpbuf).decode("latin-1", errors="replace")
        st.tmpbuf.clear()

    # ---- Mob extraction ----

    def _try_flush_mob(self, st: ProxyState):
        """Process accumulated mob name text and add it if valid."""
        if not st.mob_text_buf:
            return
        name = bytes(st.mob_text_buf).decode("latin-1", errors="replace").strip()
        st.mob_text_buf.clear()
        if _is_valid_mob_name(name):
            st.add_pending_mob(name, st.current_color == 1)

    def on_text(self, parser, buf, length=None):
        st = self.st
        data = buf if length is None else buf[:length]
        st.obuf.extend(data)

        i = 0
        n = len(data)
        while i < n:
            # ESC[1;31m or ESC[1;32m -- color start
            if (
                i + 7 <= n
                and data[i] == 0x1B and data[i + 1] == 0x5B
                and data[i + 2] == 0x31 and data[i + 3] == 0x3B
                and data[i + 4] == 0x33
                and data[i + 5] in (0x31, 0x32)
                and data[i + 6] == 0x6D
            ):
                # Flush any previous buffered text before switching color
                if st.mob_text_buf:
                    self._try_flush_mob(st)
                st.current_color = 1 if data[i + 5] == 0x31 else 0
                i += 7
                continue

            # ESC[0m -- color reset
            if (
                i + 4 <= n
                and data[i] == 0x1B and data[i + 1] == 0x5B
                and data[i + 2] == 0x30 and data[i + 3] == 0x6D
            ):
                self._try_flush_mob(st)
                st.current_color = -1
                i += 4
                continue

            # "Obvious exits" triggers mob zone
            if (
                not st.in_mob_zone
                and n - i >= 13
                and data[i:i + 13] == b"Obvious exits"
            ):
                st.in_mob_zone = True
                st.mob_text_buf.clear()
                st.current_color = -1
                i += 13
                continue

            # Inside mob zone with active color: accumulate text
            if st.in_mob_zone and st.current_color >= 0:
                ch = data[i]
                if ch in (0x0D, 0x0A):
                    self._try_flush_mob(st)
                    st.current_color = -1
                    i += 1
                    continue
                else:
                    st.mob_text_buf.append(ch)
                    i += 1
                    continue

            # Regular text outside mob zone: reset tracking
            if ch := data[i] if i < n else None:
                if ch in (0x0D, 0x0A) and st.in_mob_zone:
                    # Newline outside color block in mob zone = end of mob section
                    st.in_mob_zone = False
                    st.current_color = -1
                    st.mob_text_buf.clear()

            i += 1

    def on_telnet_command(self, parser, buf, length=None):
        st = self.st
        data = buf if length is None else buf[:length]
        st.obuf.extend(data)
