"""
Mapping engine - Stages 2 to 5.

  Stage 2  read_and_rename   Read the source file, apply row filters, keep mapped columns,
                             rename them to internal names.
  Stage 3  apply_transforms  Run pre_transform + transform for every field
                             (plus distinct_on and generate_id).
  Stage 4  handle_missing    Turn empty markers into real nulls; replace unknown values.
  Stage 5  validate          Cast types, check required fields, primary keys,
                             foreign keys and allowed values.

Data problems never stop the run: bad rows are rejected or flagged,
and every issue is recorded in DataReport (Stage 6 will write it to a file).
"""
import os
import re
import pandas as pd

STAY_KEY = "_stay_id"          # helper column: source patientunitstayid, dropped at the end
MISSING_MARKERS = ["", "NULL", "null", "NaN", "nan", "None", "N/A", "n/a"]


# ---------------------------------------------------------------- report
class DataReport:
    """Collects data issues (not config issues) for every entity."""

    def __init__(self):
        self.issues = []          # list of dicts: entity, field, level, issue, rows, example

    def add(self, entity, field, level, issue, rows, example=None):
        if rows:
            self.issues.append({"entity": entity, "field": field, "level": level,
                                "issue": issue, "rows": int(rows),
                                "example": None if example is None else str(example)})

    def print_entity(self, entity):
        for i in self.issues:
            if i["entity"] == entity:
                ex = f"  e.g. {i['example']!r}" if i["example"] else ""
                print(f"   [{i['level']}] {i['field']}: {i['issue']} ({i['rows']} rows){ex}")


# ---------------------------------------------------------------- helpers
def build_order(config):
    """Order entities so each one comes after everything it depends_on."""
    entities, done, order = config["entities"], set(), []

    def visit(name):
        if name in done:
            return
        for dep in entities[name].get("depends_on", []):
            visit(dep)
        done.add(name)
        order.append(name)

    for name in entities:
        visit(name)
    return order


def load_admit_times(config):
    """Real-looking ICU admission datetime for each stay (used by offset_to_datetime)."""
    tr = config["time_reference"]
    path = os.path.join(config["source"]["path"], tr["source_table"] + ".csv.gz")
    p = pd.read_csv(path, usecols=[tr["key_column"], tr["admit_time_column"], tr["visit_number_column"]])
    admit = (pd.to_datetime(tr["base_date"] + " " + p[tr["admit_time_column"]].astype(str), errors="coerce")
             + pd.to_timedelta((p[tr["visit_number_column"]] - 1) * tr["days_between_visits"], unit="D"))
    return pd.Series(admit.values, index=p[tr["key_column"]])


def apply_row_filter(df, rule):
    col, op, val = rule["column"], rule["operator"], rule.get("value")
    if op == "not_null":
        return df[df[col].notna()]
    if op == "not_equals":
        return df[df[col].astype(str).str.strip().str.lower() != str(val).lower()]
    if op == "equals":
        return df[df[col].astype(str).str.strip().str.lower() == str(val).lower()]
    if op == "in":
        return df[df[col].isin(val)]
    raise ValueError(f"unknown row_filter operator '{op}'")


# ---------------------------------------------------------------- stage 2
def read_and_rename(config, entity, report):
    spec = config["entities"][entity]
    path = os.path.join(config["source"]["path"], spec["file"])
    src = pd.read_csv(path, low_memory=False)
    n_read = len(src)

    for rule in spec.get("row_filters", []):
        before = len(src)
        src = apply_row_filter(src, rule)
        report.add(entity, rule["column"], "INFO", f"removed by filter '{rule['operator']}'",
                   before - len(src))

    out = pd.DataFrame(index=src.index)
    for field, f in spec["fields"].items():
        col = f.get("source_column")
        out[field] = src[col] if col else pd.NA       # no source -> empty for now
    if "patientunitstayid" in src.columns:
        out[STAY_KEY] = src["patientunitstayid"]       # needed by offset_to_datetime

    print(f"   Stage 2: read {n_read} rows, kept {len(out)} after filters, {len(spec['fields'])} fields")
    return out.reset_index(drop=True)


# ---------------------------------------------------------------- stage 3
def t_normalize_text(s, f, ctx):
    return s.where(s.isna(), s.astype(str).str.upper().str.strip())


def t_value_mapping(s, f, ctx):
    mapping = f["value_mapping"]
    return s.map(lambda v: mapping.get(v, v) if pd.notna(v) else v)


def t_extract_unit(s, f, ctx):
    return s.astype("string").str.extract(r"([A-Za-z%][A-Za-z%/]*)", expand=False)


def t_parse_frequency(s, f, ctx):
    fmap, patterns = f.get("frequency_map", {}), f.get("patterns", [])
    skip = f.get("unscheduled_keywords", [])

    def parse(v):
        if pd.isna(v):
            return None
        text = str(v).upper().strip()
        if any(k in text for k in skip):
            return None
        for key, hours in fmap.items():
            if text == key or text.startswith(key + " "):
                return hours
        for p in patterns:
            m = re.search(p, text)
            if m:
                return float(m.group(1))
        return None
    return s.map(parse)


def t_offset_to_datetime(s, f, ctx):
    admit = ctx["df"][STAY_KEY].map(ctx["admit_times"])
    return admit + pd.to_timedelta(pd.to_numeric(s, errors="coerce"), unit="m")


def t_lookup(s, f, ctx):
    lk = f["lookup"]
    target = ctx["built"][lk["entity"]]
    table = dict(zip(target[lk["match_field"]], target[lk["return_field"]]))
    return s.map(table)


TRANSFORMS = {
    "copy": lambda s, f, ctx: s,
    "normalize_text": t_normalize_text,
    "value_mapping": t_value_mapping,
    "extract_unit": t_extract_unit,
    "parse_frequency": t_parse_frequency,
    "offset_to_datetime": t_offset_to_datetime,
    "lookup": t_lookup,
}


def apply_transforms(config, entity, df, ctx, report):
    spec = config["entities"][entity]
    ctx = {**ctx, "df": df}
    for field, f in spec["fields"].items():
        for key in ["pre_transform", "transform"]:
            name = f.get(key)
            if name and name != "generate_id":
                df[field] = TRANSFORMS[name](df[field], f, ctx)
        if f.get("transform") == "lookup":
            report.add(entity, field, "WARNING", "lookup found no match",
                       df[field].isna().sum())

    # distinct_on: one row per value (e.g. one row per drug name)
    key = spec.get("distinct_on")
    if key:
        agg = {}
        for field, f in spec["fields"].items():
            if field in (key, STAY_KEY) or f.get("transform") == "generate_id":
                continue
            if f.get("aggregate") == "most_common":
                agg[field] = lambda x: x.mode().iloc[0] if not x.mode().empty else pd.NA
            else:
                agg[field] = "first"
        before = len(df)
        df = df.groupby(key, dropna=True).agg(agg).reset_index() if agg else \
            df[[key]].dropna().drop_duplicates().reset_index(drop=True)
        for field, f in spec["fields"].items():
            if field not in df.columns:
                df[field] = pd.NA
        report.add(entity, key, "INFO", "merged duplicate rows (distinct_on)", before - len(df))

    # generate_id: sequential integers after distinct
    for field, f in spec["fields"].items():
        if f.get("transform") == "generate_id":
            df[field] = range(1, len(df) + 1)

    print(f"   Stage 3: transforms applied, {len(df)} rows")
    return df


# ---------------------------------------------------------------- stage 4
def handle_missing(config, entity, df, report):
    spec = config["entities"][entity]
    for field, f in spec["fields"].items():
        s = df[field]
        if s.dtype == object or str(s.dtype) == "string":
            stripped = s.astype("string").str.strip()
            is_marker = stripped.isin(MISSING_MARKERS) & s.notna()
            report.add(entity, field, "INFO", "empty marker turned into null", is_marker.sum(),
                       s[is_marker].iloc[0] if is_marker.any() else None)
            df[field] = s.mask(is_marker)

        allowed = f.get("allowed_values")
        if allowed and "unknown_value" in f:
            bad = df[field].notna() & ~df[field].isin(allowed)
            report.add(entity, field, "WARNING",
                       f"value not allowed, replaced with '{f['unknown_value']}'", bad.sum(),
                       df.loc[bad, field].iloc[0] if bad.any() else None)
            df.loc[bad, field] = f["unknown_value"]
    print(f"   Stage 4: missing and unknown values handled")
    return df


# ---------------------------------------------------------------- stage 5
def cast(s, type_name):
    if type_name == "integer":
        return pd.to_numeric(s, errors="coerce").round().astype("Int64")
    if type_name == "float":
        return pd.to_numeric(s, errors="coerce")
    if type_name == "datetime":
        return pd.to_datetime(s, errors="coerce")
    return s.astype("string")


def validate(config, entity, df, built, report):
    spec = config["entities"][entity]
    reject = pd.Series(False, index=df.index)

    for field, f in spec["fields"].items():
        before = df[field].notna()
        df[field] = cast(df[field], f["type"])
        failed = before & df[field].isna()
        report.add(entity, field, "WARNING", f"could not convert to {f['type']}, set to null",
                   failed.sum(), None)

        if f.get("required"):
            missing = df[field].isna()
            report.add(entity, field, "ERROR", "required value missing, row rejected", missing.sum())
            reject |= missing

        allowed = f.get("allowed_values")
        if allowed:
            bad = df[field].notna() & ~df[field].isin(allowed)
            report.add(entity, field, "WARNING", "value not in allowed_values", bad.sum(),
                       df.loc[bad, field].iloc[0] if bad.any() else None)

        fk = f.get("foreign_key")
        if fk:
            parent, pfield = fk.split(".")
            orphan = df[field].notna() & ~df[field].isin(built[parent][pfield])
            report.add(entity, field, "ERROR", f"no matching {fk}, row rejected", orphan.sum(),
                       df.loc[orphan, field].iloc[0] if orphan.any() else None)
            reject |= orphan

    pk = spec["primary_key"]
    # only compare rows that are still valid, so a rejected row cannot block a good one
    dup = pd.Series(False, index=df.index)
    ok = ~reject & df[pk].notna()
    dup[ok] = df.loc[ok, pk].duplicated(keep="first")
    report.add(entity, pk, "ERROR", "duplicate primary key, row rejected", dup.sum(),
               df.loc[dup, pk].iloc[0] if dup.any() else None)
    reject |= dup

    df = df[list(spec["fields"]) + ([STAY_KEY] if STAY_KEY in df.columns else [])]  # config order
    rejected = df[reject].drop(columns=[STAY_KEY], errors="ignore")
    clean = df[~reject].drop(columns=[STAY_KEY], errors="ignore").reset_index(drop=True)
    print(f"   Stage 5: {len(clean)} valid rows, {len(rejected)} rejected")
    return clean, rejected


# ---------------------------------------------------------------- run stages 2-5
def map_all(config):
    report = DataReport()
    ctx = {"admit_times": load_admit_times(config), "built": {}}
    rejected_all = {}
    for entity in build_order(config):
        print(f"\n== {entity} ==")
        df = read_and_rename(config, entity, report)
        df = apply_transforms(config, entity, df, ctx, report)
        df = handle_missing(config, entity, df, report)
        clean, rejected = validate(config, entity, df, ctx["built"], report)
        ctx["built"][entity] = clean
        rejected_all[entity] = rejected
        report.print_entity(entity)
    return ctx["built"], rejected_all, report
