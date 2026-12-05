"""
Stage 6 - Write the data quality report.

Creates in the output folder:
  data_quality_report.csv   one row per issue (entity, field, level, issue, rows, example)
  load_summary.csv          rows kept and rejected per entity
  <Entity>_rejected.csv     the rejected rows themselves, for review
"""
import os
import pandas as pd


def write_report(tables, rejected, report, out_dir="data/mapped"):
    os.makedirs(out_dir, exist_ok=True)

    issues = pd.DataFrame(report.issues, columns=["entity", "field", "level", "issue", "rows", "example"])
    issues.to_csv(os.path.join(out_dir, "data_quality_report.csv"), index=False)

    def total(name, level):
        return int(issues[(issues.entity == name) & (issues.level == level)]["rows"].sum())

    summary = pd.DataFrame([
        {"entity": name,
         "valid_rows": len(tables[name]),
         "rejected_rows": len(rejected[name]),
         "errors": total(name, "ERROR"),
         "warnings": total(name, "WARNING")}
        for name in tables])
    summary.to_csv(os.path.join(out_dir, "load_summary.csv"), index=False)

    for name, df in tables.items():
        df.to_csv(os.path.join(out_dir, f"{name}.csv"), index=False)
    for name, df in rejected.items():
        path = os.path.join(out_dir, f"{name}_rejected.csv")
        if len(df):
            df.to_csv(path, index=False)
        elif os.path.exists(path):
            os.remove(path)          # remove an old file from a previous run

    print("\n== Stage 6: data quality summary ==")
    print(summary.to_string(index=False))
    print(f"\nFull report: {os.path.join(out_dir, 'data_quality_report.csv')}")
    return summary
