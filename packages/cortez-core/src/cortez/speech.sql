-- Every row records speech with no destination and no addressees.
-- Position orders even identical remarks recorded in the same millisecond.
CREATE TABLE IF NOT EXISTS self_speech (
    position INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE DEFAULT (lower(hex(randomblob(16)))),
    speaker_id TEXT NOT NULL REFERENCES participant(id),
    content TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
) STRICT;
