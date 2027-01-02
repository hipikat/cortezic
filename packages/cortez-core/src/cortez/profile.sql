-- Names may change or coincide. Each creation gets 128 random bits.
CREATE TABLE IF NOT EXISTS participant (
    id TEXT PRIMARY KEY DEFAULT (lower(hex(randomblob(16)))),
    kind TEXT NOT NULL CHECK (kind IN ('human', 'agent'))
) STRICT;

-- A participant can introduce themselves later, even without a name.
CREATE TABLE IF NOT EXISTS profile (
    participant_id TEXT PRIMARY KEY REFERENCES participant(id),
    name TEXT CHECK (
        instr(name, char(0)) = 0 AND
        -- SQLite's one-argument trim only strips ASCII spaces. Use Unicode
        -- White_Space here too, including for edits in a SQLite client.
        trim(name, char(
            0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x20, 0x85, 0xA0, 0x1680,
            0x2000, 0x2001, 0x2002, 0x2003, 0x2004, 0x2005,
            0x2006, 0x2007, 0x2008, 0x2009, 0x200A,
            0x2028, 0x2029, 0x202F, 0x205F, 0x3000
        )) <> ''
    ),
    address TEXT,
    pronouns TEXT,
    introduction TEXT,
    CHECK (coalesce(name, address, pronouns, introduction) IS NOT NULL)
) STRICT;
