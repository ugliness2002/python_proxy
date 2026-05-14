from dataclasses import dataclass


@dataclass
class Mob:
    room_id: str
    area: str
    name: str
    aggressive: bool  # True = red/hostile, False = green/friendly
