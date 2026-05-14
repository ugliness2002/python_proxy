CREATE TABLE IF NOT EXISTS room (
    id TEXT PRIMARY KEY,
    shortdesc TEXT NOT NULL,
    longdesc TEXT NOT NULL,
    area TEXT,
    indoors BOOLEAN NOT NULL DEFAULT FALSE,
    exits TEXT,
    syntax TEXT DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS exit (
    direction TEXT NOT NULL,
    source TEXT NOT NULL REFERENCES room(id),
    destination TEXT NOT NULL REFERENCES room(id),
    PRIMARY KEY(direction, source, destination)
);

CREATE TABLE IF NOT EXISTS mob (
    id SERIAL PRIMARY KEY,
    room_id TEXT NOT NULL REFERENCES room(id),
    area TEXT,
    name TEXT NOT NULL,
    aggressive BOOLEAN NOT NULL DEFAULT FALSE,
    first_seen TIMESTAMP NOT NULL DEFAULT NOW(),
    UNIQUE(room_id, name)
);
