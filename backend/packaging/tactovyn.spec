# PyInstaller build of the desktop program.
#
#   cd backend
#   uv sync --group desktop
#   (cd ../frontend && npm ci && npm run build)
#   uv run pyinstaller packaging/tactovyn.spec --noconfirm
#
# Result: dist/Tactovyn/ (Tactovyn.exe on Windows plus its files). Market data is never
# part of the bundle; each user downloads their own copy from inside the program.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

backend = Path(SPECPATH).parent
frontend_dist = backend.parent / "frontend" / "dist"
if not (frontend_dist / "index.html").is_file():
    raise SystemExit("build the frontend first: (cd frontend && npm ci && npm run build)")

icon = backend / "packaging" / "tactovyn.ico"

analysis = Analysis(
    [str(backend / "app" / "desktop.py")],
    pathex=[str(backend)],
    datas=[
        (str(frontend_dist), "frontend_dist"),
        (str(backend / "alembic"), "alembic"),
        (str(backend / "alembic.ini"), "."),
    ],
    hiddenimports=[
        *collect_submodules("app"),
        *collect_submodules("uvicorn"),
        "sqlalchemy.dialects.sqlite",
        "logging.config",
        # The program's own window on Windows: the .NET bridge and the WebView2 backend
        # are chosen at run time, so they are named here rather than left to detection.
        *(
            ["clr", "clr_loader", "webview.platforms.winforms", "webview.platforms.edgechromium"]
            if sys.platform == "win32"
            else []
        ),
    ],
    # The desktop program uses SQLite; the PostgreSQL driver is for the cloud service.
    excludes=["psycopg", "psycopg_binary", "pytest", "mypy", "ruff"],
    noarchive=False,
)
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="Tactovyn",
    console=False,
    icon=str(icon) if icon.is_file() else None,
)
COLLECT(exe, analysis.binaries, analysis.datas, name="Tactovyn")
