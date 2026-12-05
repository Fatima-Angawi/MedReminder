"""
Stage 1 - Validate the mapping configuration before touching any data.

Checks:
  1. The config has the sections the engine needs.
  2. Every transform name is one the engine knows.
  3. Every source file exists.
  4. Every source_column exists in its source file (reads the header only).
  5. Every depends_on / lookup / foreign_key points to a real entity and field.

Config errors stop the run. A wrong config is a bug, so we fail fast
before processing any data.

Usage:  python stage1_validate_config.py mapping_config.json
"""
import json
import os
import sys
import difflib
import pandas as pd


class ConfigReport:
    """Collects errors and warnings so we can show all problems at once."""

    def __init__(self):
        self.errors = []
        self.warnings = []

    def error(self, where, msg):
        self.errors.append(f"[ERROR]   {where}: {msg}")

    def warn(self, where, msg):
        self.warnings.append(f"[WARNING] {where}: {msg}")

    def print_summary(self):
        for line in self.errors + self.warnings:
            print(line)
        print(f"\n{len(self.errors)} error(s), {len(self.warnings)} warning(s)")


def load_config(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def check_structure(config, report):
    """Check 1: top-level sections exist."""
    for section in ["source", "time_reference", "transforms", "entities"]:
        if section not in config:
            report.error("config", f"missing section '{section}'")


def check_transforms(config, report):
    """Check 2: every transform used in a field is in the transforms vocabulary."""
    known = set(config.get("transforms", {}))
    for entity, spec in config["entities"].items():
        for field, f in spec["fields"].items():
            for key in ["transform", "pre_transform"]:
                name = f.get(key)
                if name is not None and name not in known:
                    report.error(f"{entity}.{field}", f"unknown {key} '{name}'")


def read_header(path):
    """Read only the column names of a CSV, not the data."""
    return list(pd.read_csv(path, nrows=0).columns)


def check_source_columns(config, report):
    """Checks 3 and 4: files exist and every source_column is in its file."""
    base = config["source"]["path"]
    headers = {}
    for entity, spec in config["entities"].items():
        path = os.path.join(base, spec["file"])
        if path not in headers:
            if not os.path.exists(path):
                report.error(entity, f"source file not found: {path}")
                headers[path] = None
                continue
            headers[path] = read_header(path)
        columns = headers[path]
        if columns is None:
            continue

        used = [(f"{entity}.{name}", f["source_column"], f.get("required", False))
                for name, f in spec["fields"].items() if f.get("source_column")]
        used += [(f"{entity}.row_filters", rf["column"], True)
                 for rf in spec.get("row_filters", [])]

        for where, col, required in used:
            if col in columns:
                continue
            hint = difflib.get_close_matches(col, columns, n=1)
            hint = f" (did you mean '{hint[0]}'?)" if hint else ""
            report.error(where, f"source column '{col}' not in {spec['file']}{hint}")


def check_references(config, report):
    """Check 5: depends_on, lookup and foreign_key point to real entities and fields."""
    entities = config["entities"]

    def field_exists(ref):
        ent, _, fld = ref.partition(".")
        return ent in entities and fld in entities[ent]["fields"]

    for entity, spec in entities.items():
        for dep in spec.get("depends_on", []):
            if dep not in entities:
                report.error(entity, f"depends_on unknown entity '{dep}'")
        for name, f in spec["fields"].items():
            where = f"{entity}.{name}"
            if "foreign_key" in f and not field_exists(f["foreign_key"]):
                report.error(where, f"foreign_key '{f['foreign_key']}' does not exist")
            if f.get("transform") == "lookup":
                lk = f.get("lookup", {})
                for key in ["match_field", "return_field"]:
                    if not field_exists(f"{lk.get('entity')}.{lk.get(key)}"):
                        report.error(where, f"lookup {key} '{lk.get('entity')}.{lk.get(key)}' does not exist")
                if lk.get("entity") not in spec.get("depends_on", []):
                    report.warn(where, f"lookup uses '{lk.get('entity')}' but it is not in depends_on")
            if f.get("transform") == "value_mapping" and "value_mapping" not in f:
                report.error(where, "transform is value_mapping but no value_mapping dictionary")
            if f.get("source_column") is None and f.get("transform") not in (None, "generate_id"):
                report.error(where, f"transform '{f.get('transform')}' needs a source_column")


def validate(config_path):
    report = ConfigReport()
    config = load_config(config_path)
    check_structure(config, report)
    if report.errors:            # cannot continue without the main sections
        report.print_summary()
        return False
    check_transforms(config, report)
    check_source_columns(config, report)
    check_references(config, report)
    report.print_summary()
    return not report.errors


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "mapping_config.json"
    ok = validate(path)
    print("\nConfig is valid ✅" if ok else "\nFix the errors above before running the engine ❌")
    sys.exit(0 if ok else 1)
