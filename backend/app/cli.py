"""Admin CLI. Data import is offline; the web runtime only reads datasets."""

from __future__ import annotations

import argparse
import datetime as dt
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from app.application.market_data import check_months, exness_month_id, import_exness_month
from app.config import get_settings
from app.domain.market.instrument import SUPPORTED_SYMBOLS
from app.infrastructure.marketdata.exness import DownloadError
from app.infrastructure.marketdata.importer import DatasetImportError, ImportRequest, import_dataset
from app.infrastructure.marketdata.manifest import load_manifest, verify_files
from app.infrastructure.marketdata.monthly import month_text
from app.infrastructure.marketdata.synthetic import GENERATOR_VERSION, generate_ticks, write_csv

if TYPE_CHECKING:
    from sqlalchemy.orm import Session, sessionmaker


def _synthetic_id(symbol: str, start: dt.date, end_exclusive: dt.date) -> str:
    last = end_exclusive - dt.timedelta(days=1)
    return f"synthetic-{symbol.lower()}-{start:%Y%m%d}-{last:%Y%m%d}-v1"


def cmd_seed_synthetic(args: argparse.Namespace) -> int:
    """Generate and import the labelled synthetic datasets (idempotent)."""
    root: Path = args.out or get_settings().market_data_dir
    start = dt.date.fromisoformat(args.start)
    end_exclusive = dt.date.fromisoformat(args.end) + dt.timedelta(days=1)
    for symbol in args.symbols:
        dataset_id = _synthetic_id(symbol, start, end_exclusive)
        if (root / dataset_id).exists():
            print(f"{dataset_id}: already present, skipped")
            continue
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / f"SYNTHETIC_{symbol}_{start:%Y%m%d}.csv"
            ts, bid, ask = generate_ticks(symbol, start, end_exclusive)
            write_csv(csv_path, symbol, ts, bid, ask)
            manifest = import_dataset(
                ImportRequest(
                    dataset_id=dataset_id,
                    label=f"SYNTHETIC {symbol} {start:%Y-%m-%d} – {args.end}",
                    symbol=symbol,
                    provider="Tactovyn synthetic generator",
                    quote_group=GENERATOR_VERSION,
                    synthetic=True,
                    permission_status="SYNTHETIC_NO_LICENSE_REQUIRED",
                    source_files=(csv_path,),
                    output_root=root,
                    notes=(
                        "Generated data, not market prices. For engineering and UI work only.",
                        "Trading hours and spreads are assumptions, not broker facts.",
                    ),
                )
            )
        print(f"{dataset_id}: {manifest.quality.tick_count:,} ticks imported")
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    root: Path = args.out or get_settings().market_data_dir
    try:
        manifest = import_dataset(
            ImportRequest(
                dataset_id=args.dataset_id,
                label=args.label or args.dataset_id,
                symbol=args.symbol,
                provider=args.provider,
                quote_group=args.quote_group,
                synthetic=False,
                permission_status=args.permission,
                source_files=tuple(args.files),
                output_root=root,
                gap_threshold_minutes=args.gap_minutes,
            )
        )
    except DatasetImportError as exc:
        print(f"import rejected: {exc}", file=sys.stderr)
        return 1
    quality = manifest.quality
    print(f"{manifest.id}: {quality.tick_count:,} ticks, {len(manifest.gaps)} gaps "
          f"({quality.unexpected_gap_count} unexpected)")  # fmt: skip
    return 0


def _parse_month(text: str) -> tuple[int, int]:
    year, month = text.split("-")
    return int(year), int(month)


def cmd_download_exness(args: argparse.Namespace) -> int:
    """Download months from Exness' public archive; each month becomes its own dataset."""
    from app.application.errors import AppError

    settings = get_settings()
    root: Path = args.out or settings.market_data_dir
    try:
        months = check_months(
            args.symbol,
            _parse_month(args.first),
            _parse_month(args.last),
            dt.datetime.now(dt.UTC).date(),
        )
    except AppError as exc:
        print(f"failed: {exc.message}", file=sys.stderr)
        return 1
    for month in months:
        dataset_id = exness_month_id(args.symbol, month)
        if (root / dataset_id).exists():
            print(f"{dataset_id}: already present, skipped")
            continue
        print(f"downloading {args.symbol} {month_text(month)} …", flush=True)
        try:
            manifest = import_exness_month(
                symbol=args.symbol,
                month=month,
                raw_dir=settings.data_dir / "raw" / "exness",
                market_root=root,
            )
        except (DownloadError, DatasetImportError) as exc:
            print(f"failed: {exc}", file=sys.stderr)
            return 1
        quality = manifest.quality
        print(f"{manifest.id}: {quality.tick_count:,} ticks, {len(manifest.gaps)} gaps "
              f"({quality.unexpected_gap_count} unexpected)")  # fmt: skip
    return 0


def cmd_worker(args: argparse.Namespace) -> int:
    """Run queued automatic backtests until interrupted (for a separate worker process)."""
    import time

    from app.application.auto import Worker
    from app.infrastructure.db.engine import make_engine, make_session_factory, run_migrations
    from app.infrastructure.marketdata.reader import MarketDataStore

    settings = get_settings()
    run_migrations(settings.resolved_database_url)
    sessions = make_session_factory(make_engine(settings.resolved_database_url))
    worker = Worker(sessions, MarketDataStore(settings.market_data_dir))
    print(f"worker {worker.worker_id} started")
    try:
        while True:
            worker.fail_abandoned()
            if not worker.run_next():
                time.sleep(args.poll)
    except KeyboardInterrupt:
        return 0


def _database() -> sessionmaker[Session]:
    from app.infrastructure.db.engine import make_engine, make_session_factory, run_migrations

    url = get_settings().resolved_database_url
    run_migrations(url)
    return make_session_factory(make_engine(url))


def cmd_user(args: argparse.Namespace) -> int:
    """Manage the cloud service's accounts, in the database TACTOVYN_DATABASE_URL names."""
    from app.application import accounts
    from app.application.errors import AppError

    with _database()() as db:
        try:
            if args.user_command == "list":
                for user in accounts.list_users(db):
                    state = "" if user.active else "  (disabled)"
                    print(f"{user.username:<24} {user.role:<9}{state}")
                return 0
            if args.user_command in ("add", "password"):
                password = args.password or accounts.generate_password()
                if args.user_command == "add":
                    user = accounts.create_user(db, args.username, password, args.role.upper())
                else:
                    user = accounts.set_password(db, args.username, password)
                db.commit()
                print(f"account: {user.username} ({user.role})")
                if not args.password:
                    print(f"password: {password}")
                    print("Shown once. Give it to the person and ask them to change it.")
                return 0
            user = accounts.set_active(db, args.username, args.user_command == "enable")
            db.commit()
            print(f"account: {user.username} is {'active' if user.active else 'disabled'}")
            return 0
        except AppError as exc:
            print(f"failed: {exc.message}", file=sys.stderr)
            return 1


def cmd_verify(args: argparse.Namespace) -> int:
    root: Path = args.out or get_settings().market_data_dir
    dataset_dir = root / args.dataset_id
    manifest = load_manifest(dataset_dir)
    problems = verify_files(dataset_dir, manifest)
    for problem in problems:
        print(problem, file=sys.stderr)
    print(f"{manifest.id}: {'FAILED' if problems else 'OK'} content_hash={manifest.content_hash()}")
    return 1 if problems else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tactovyn")
    sub = parser.add_subparsers(dest="command", required=True)
    data = sub.add_parser("data", help="market data administration").add_subparsers(
        dest="data_command", required=True
    )

    seed = data.add_parser("seed-synthetic", help="generate + import labelled synthetic datasets")
    seed.add_argument("--start", default="2025-03-01")
    seed.add_argument("--end", default="2025-03-31", help="inclusive")
    seed.add_argument("--symbols", nargs="+", default=["EURUSD", "XAUUSD"])
    seed.add_argument("--out", type=Path)
    seed.set_defaults(func=cmd_seed_synthetic)

    imp = data.add_parser("import", help="import real tick CSV files as a new dataset")
    imp.add_argument("dataset_id")
    imp.add_argument("files", nargs="+", type=Path)
    imp.add_argument("--symbol", required=True, choices=SUPPORTED_SYMBOLS)
    imp.add_argument("--provider", required=True)
    imp.add_argument("--quote-group", required=True)
    imp.add_argument("--permission", required=True, choices=["UNVERIFIED", "LICENSED"])
    imp.add_argument("--label")
    imp.add_argument("--gap-minutes", type=float, default=10.0)
    imp.add_argument("--out", type=Path)
    imp.set_defaults(func=cmd_import)

    exness = data.add_parser("download-exness", help="download + import Exness tick history")
    exness.add_argument("--symbol", required=True, choices=SUPPORTED_SYMBOLS)
    exness.add_argument("--first", required=True, help="first month, YYYY-MM")
    exness.add_argument("--last", required=True, help="last month, YYYY-MM (inclusive)")
    exness.add_argument("--out", type=Path)
    exness.set_defaults(func=cmd_download_exness)

    verify = data.add_parser("verify", help="re-hash dataset files against the manifest")
    verify.add_argument("dataset_id")
    verify.add_argument("--out", type=Path)
    verify.set_defaults(func=cmd_verify)

    user = sub.add_parser("user", help="cloud accounts (invited users)").add_subparsers(
        dest="user_command", required=True
    )
    add = user.add_parser("add", help="create an account; prints a generated password")
    add.add_argument("username")
    add.add_argument("--role", choices=["investor", "admin"], default="investor")
    add.add_argument("--password", help="set this password instead of generating one")
    password = user.add_parser("password", help="reset a password and end its sign-ins")
    password.add_argument("username")
    password.add_argument("--password", help="set this password instead of generating one")
    user.add_parser("list", help="list accounts")
    for name in ("disable", "enable"):
        user.add_parser(name, help=f"{name} an account").add_argument("username")
    for parser_ in user.choices.values():
        parser_.set_defaults(func=cmd_user)

    worker = sub.add_parser("worker", help="run queued automatic backtests")
    worker.add_argument("--poll", type=float, default=1.0, help="seconds between checks")
    worker.set_defaults(func=cmd_worker)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result: int = args.func(args)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
