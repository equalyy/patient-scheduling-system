PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS doctors (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, specialty TEXT NOT NULL,
    teacher TEXT NOT NULL UNIQUE,
    before INTEGER NOT NULL CHECK(before BETWEEN 0 AND 180),
    after INTEGER NOT NULL CHECK(after BETWEEN 0 AND 180),
    active INTEGER NOT NULL CHECK(active IN (0,1))
);
CREATE TABLE IF NOT EXISTS patients (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, phone TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS services (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL,
    duration INTEGER NOT NULL CHECK(duration BETWEEN 15 AND 180 AND duration%15=0),
    price INTEGER NOT NULL CHECK(price>=0), active INTEGER NOT NULL CHECK(active IN (0,1))
);
CREATE TABLE IF NOT EXISTS shifts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, doctor INTEGER NOT NULL REFERENCES doctors,
    start STAMP NOT NULL, end STAMP NOT NULL CHECK(end>start)
);
CREATE TABLE IF NOT EXISTS imports (
    id INTEGER PRIMARY KEY, doctor INTEGER NOT NULL REFERENCES doctors,
    filename TEXT NOT NULL, checksum TEXT NOT NULL, since DAY NOT NULL, until DAY NOT NULL,
    at STAMP NOT NULL, result TEXT NOT NULL, added INTEGER DEFAULT 0,
    changed INTEGER DEFAULT 0, removed INTEGER DEFAULT 0, conflicts INTEGER DEFAULT 0,
    error TEXT
);
-- doctor is a foreign key to a unique university teacher. Renaming a teacher
-- identifier keeps the lessons attached to the same person.
CREATE TABLE IF NOT EXISTS lessons (
    id INTEGER PRIMARY KEY, external TEXT NOT NULL, doctor INTEGER NOT NULL REFERENCES doctors,
    start STAMP NOT NULL, end STAMP NOT NULL CHECK(end>start), subject TEXT NOT NULL,
    location TEXT NOT NULL, active INTEGER NOT NULL, last_import INTEGER NOT NULL REFERENCES imports,
    UNIQUE(doctor,external)
);
CREATE TABLE IF NOT EXISTS visits (
    id INTEGER PRIMARY KEY, doctor INTEGER NOT NULL REFERENCES doctors,
    patient INTEGER NOT NULL REFERENCES patients, service INTEGER NOT NULL REFERENCES services,
    start STAMP NOT NULL, end STAMP NOT NULL CHECK(end>start),
    duration INTEGER NOT NULL, price INTEGER NOT NULL, status TEXT NOT NULL
    CHECK(status IN ('planned','done','cancelled','missed')),
    comment TEXT NOT NULL, conflict TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY, at STAMP NOT NULL, kind TEXT NOT NULL, target INTEGER NOT NULL,
    action TEXT NOT NULL, previous TEXT NOT NULL, current TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS previews (
    token TEXT PRIMARY KEY, doctor INTEGER NOT NULL REFERENCES doctors,
    filename TEXT NOT NULL, since DAY NOT NULL, until DAY NOT NULL,
    payload BLOB NOT NULL, version TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS demo (start DAY PRIMARY KEY);
CREATE INDEX IF NOT EXISTS schedule ON visits(doctor,start);
CREATE INDEX IF NOT EXISTS patient_schedule ON visits(patient,start);
CREATE INDEX IF NOT EXISTS classes ON lessons(doctor,start);
CREATE INDEX IF NOT EXISTS work ON shifts(doctor,start);
CREATE INDEX IF NOT EXISTS log ON history(kind,target);

-- Local entries survive full university snapshots. Existing databases only need
-- these additive definitions, including the shared read model for both sources.
CREATE TABLE IF NOT EXISTS manual_lessons (
    id INTEGER PRIMARY KEY,
    doctor INTEGER NOT NULL REFERENCES doctors,
    start STAMP NOT NULL, end STAMP NOT NULL CHECK(end>start),
    subject TEXT NOT NULL, location TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1))
);
CREATE INDEX IF NOT EXISTS manual_classes ON manual_lessons(doctor,start);
CREATE VIEW IF NOT EXISTS active_lessons AS
    SELECT id,doctor,start,end,subject,location,external FROM lessons WHERE active
    UNION ALL
    SELECT id,doctor,start,end,subject,location,NULL FROM manual_lessons WHERE active;
