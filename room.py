from dataclasses import dataclass, field


@dataclass
class Room:
    id: str = ""
    direction: str = ""
    shortdesc: str = ""
    longdesc: str = ""
    area: str = ""
    exits: str = ""
    indoors: int = 0
    syntax: str = ""


SEP = ";;"


def room_parse(mapmsg: str) -> Room | None:
    """Parse a BAT_MAPPER message into a Room struct."""
    cur = mapmsg
    parts = []

    for _ in range(6):
        idx = cur.find(SEP)
        if idx == -1:
            return None
        parts.append(cur[:idx])
        cur = cur[idx + len(SEP):]

    try:
        indoors_str = cur.split(SEP)[0]
        indoors = int(indoors_str)
    except (ValueError, IndexError):
        return None

    return Room(
        area=parts[0],
        id=parts[1],
        direction=parts[2],
        indoors=indoors,
        shortdesc=parts[3],
        longdesc=parts[4],
        exits=parts[5],
    )
