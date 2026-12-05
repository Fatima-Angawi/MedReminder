"""
Stage 7 - Load the mapped tables into SQLite.

  1. Build CREATE TABLE statements from the config (types, NOT NULL, PRIMARY KEY, FOREIGN KEY).
  2. Insert rows in build order (parents before children) inside one transaction.
  3. Create the system tables from system_schema.sql.
  4. Verify: row counts match and SQLite finds no foreign key violations.

Re-running replaces all tables, so the load is repeatable.
"""
import sqlite3

SQL_TYPES = {"integer": "INTEGER", "float": "REAL", "string": "TEXT", "datetime": "TEXT"}


def create_table_sql(name, spec):
    cols, fks = [], []
    for field, f in spec["fields"].items():
        col = f"    {field} {SQL_TYPES[f['type']]}"
        if field == spec["primary_key"]:
            col += " PRIMARY KEY"
        elif f.get("required"):
            col += " NOT NULL"
        cols.append(col)
        if "foreign_key" in f:
            parent, pfield = f["foreign_key"].split(".")
            fks.append(f"    FOREIGN KEY ({field}) REFERENCES {parent}({pfield})")
    return f"CREATE TABLE {name} (\n" + ",\n".join(cols + fks) + "\n);"


def to_sql_values(df, spec):
    """Datetimes as ISO text and nulls as None, so SQLite gets plain values."""
    out = df.copy()
    for field, f in spec["fields"].items():
        if f["type"] == "datetime":
            out[field] = out[field].dt.strftime("%Y-%m-%d %H:%M:%S")
    out = out.astype(object).where(out.notna(), None)
    return [tuple(r) for r in out.itertuples(index=False)]


def load(config, tables, order, db_path="medreminder.db", system_schema="system_schema.sql"):
    print(f"\n== Stage 7: loading into {db_path} ==")
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        with conn:                                   # one transaction: all or nothing
            # children before parents when dropping, so foreign keys are not broken
            for name in ["DoseLog", "Reminder", "Appointment"] + order[::-1]:
                conn.execute(f"DROP TABLE IF EXISTS {name}")
            for name in order:                       # parents before children when inserting
                spec = config["entities"][name]
                conn.execute(create_table_sql(name, spec))
                df = tables[name][list(spec["fields"])]
                marks = ",".join("?" * len(df.columns))
                conn.executemany(f"INSERT INTO {name} VALUES ({marks})", to_sql_values(df, spec))
        with open(system_schema, encoding="utf-8") as f:
            conn.executescript(f.read())
    except sqlite3.Error as e:
        conn.close()
        raise SystemExit(f"Load failed, the EHR tables were not saved: {e}")

    ok = True
    for name in order:
        n = conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
        match = n == len(tables[name])
        ok &= match
        print(f"   {name:<15} {n:>7} rows {'✅' if match else '❌ expected ' + str(len(tables[name]))}")
    violations = conn.execute("PRAGMA foreign_key_check").fetchall()
    print(f"   Foreign key violations: {len(violations)} {'✅' if not violations else '❌'}")
    system = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE name IN ('Appointment', 'Reminder', 'DoseLog')")]
    print(f"   System tables created (empty): {', '.join(system)}")
    conn.close()
    return ok and not violations
