"""Build the local SQLite reporting snapshot from a Superstore CSV."""
import argparse
from datetime import datetime, timezone
from pathlib import Path

from src.data import DATABASE, SOURCE, read_source
from src.database import build_database, connect, kpis, Scope, snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE, help="Local DD/MM/YYYY Superstore CSV")
    parser.add_argument("--database", type=Path, default=DATABASE, help="Destination SQLite snapshot")
    parser.add_argument("--report-dir", type=Path, help="Optional directory for aggregate CSVs and PNG charts")
    args = parser.parse_args()
    if args.report_dir and args.report_dir.resolve() == DATABASE.parent.resolve():
        parser.error("--report-dir must be a separate folder, such as outputs/current_reports, to protect the original reports.")
    try:
        lines, audit = read_source(args.source)
        audit["built_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        build_database(args.database, lines, audit)
        with connect(args.database) as db:
            start, end, months, _ = snapshot(db)
            scope = Scope(start, end)
            totals = kpis(db, scope)
            if args.report_dir:
                from src.reports import write_reports

                write_reports(db, scope, months, args.report_dir)
    except ImportError as error:
        parser.exit(1, f"Report dependencies are missing. Install requirements-reports.txt. {error}\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"Build failed. {error}\n")
    print(f"Retained {audit['retained_rows']:,} / {audit['raw_rows']:,} lines ({start} to {end}).")
    print(f"Revenue {totals['Revenue']:,.2f} | Profit {totals['Profit']:,.2f} | Orders {totals['Orders']:,.0f}")
    print(f"SQLite snapshot: {args.database}")


if __name__ == "__main__":
    main()
