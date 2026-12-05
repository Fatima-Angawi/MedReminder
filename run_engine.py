"""
Run the whole pipeline:
  Stage 1    validate the config       (stops on config errors)
  Stages 2-5 map every entity          (bad rows are rejected; the run continues)
  Stage 6    write the quality report  (data/mapped/)
  Stage 7    load into SQLite

Usage:  python run_engine.py [config.json] [database.db]
"""
import sys
import json
from stage1_validate_config import validate as validate_config
from mapping_engine import map_all, build_order
from stage6_report import write_report
from stage7_load import load

CONFIG = sys.argv[1] if len(sys.argv) > 1 else "mapping_config.json"
DB = sys.argv[2] if len(sys.argv) > 2 else "medreminder.db"

print("== Stage 1: validating config ==")
if not validate_config(CONFIG):
    sys.exit("Stopped: fix the config first.")

with open(CONFIG, encoding="utf-8") as f:
    config = json.load(f)

tables, rejected, report = map_all(config)
write_report(tables, rejected, report)
ok = load(config, tables, build_order(config), DB)
print("\nPipeline finished ✅" if ok else "\nPipeline finished with problems ❌ (see above)")
