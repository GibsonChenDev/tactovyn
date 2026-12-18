"""Admin CLI. Data import is offline; the web runtime only reads datasets."""

from __future__ import annotations

import argparse
import datetime as dt
import sys
import tempfile
from pathlib import Path

from app.config import get_settings
from app.infrastructure.marketdata.importer import DatasetImportError, ImportRequest, import_dataset
from app.infrastructure.marketdata.manifest import load_manifest, verify_files
from app.infrastructure.marketdata.synthetic import GENERATOR_VERSION, generate_ticks, write_csv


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
    imp.add_argument("--symbol", required=True, choices=["EURUSD", "XAUUSD"])
    imp.add_argument("--provider", required=True)
    imp.add_argument("--quote-group", required=True)
    imp.add_argument("--permission", required=True, choices=["UNVERIFIED", "LICENSED"])
    imp.add_argument("--label")
    imp.add_argument("--gap-minutes", type=float, default=10.0)
    imp.add_argument("--out", type=Path)
    imp.set_defaults(func=cmd_import)

    verify = data.add_parser("verify", help="re-hash dataset files against the manifest")
    verify.add_argument("dataset_id")
    verify.add_argument("--out", type=Path)
    verify.set_defaults(func=cmd_verify)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result: int = args.func(args)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
