"""Set up, update or reset the free demo on PythonAnywhere. Steps: docs/free-demo.md

    python3.13 ERP/demo/pythonanywhere.py           set up, or update after new code
    python3.13 ERP/demo/pythonanywhere.py --reset   erase the demo's data and start again
"""
import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent
MARK = "# Written by demo/pythonanywhere.py"
WSGI = MARK + """
import json
import os
import sys

sys.path[:0] = [{code!r}, {packages!r}]
with open({config!r}) as file:
    os.environ.update(json.load(file))

from config.wsgi import application  # noqa: E402, F401
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="erase the demo's data and start again")
    parser.add_argument("--home", type=Path, default=Path.home(), help=argparse.SUPPRESS)
    parser.add_argument("--www", type=Path, default=Path("/var/www"), help=argparse.SUPPRESS)
    options = parser.parse_args()

    found = sorted(options.www.glob("*_pythonanywhere_com_wsgi.py"))
    if len(found) != 1:
        sys.exit("Create the web app first: Web tab, Add a new web app, Manual configuration.")
    wsgi = found[0]
    host = wsgi.name.removesuffix("_wsgi.py").replace("_", ".")

    data = options.home / "broker-demo"
    data.mkdir(mode=0o700, exist_ok=True)
    packages, config, database = data / "packages", data / "config.json", data / "db.sqlite3"
    if options.reset:
        database.unlink(missing_ok=True)
        shutil.rmtree(data / "files", ignore_errors=True)

    print("Installing. This can take a few minutes.", flush=True)
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check", "--no-cache-dir",
         "--upgrade", "--target", str(packages), "-r", str(CODE / "requirements.txt")],
        check=True, env={**os.environ, "PIP_USER": "0"},
    )

    if not config.exists():
        config.touch(mode=0o600)
        config.write_text(json.dumps({
            "DJANGO_DEMO": "1",
            "DJANGO_SECRET_KEY": secrets.token_urlsafe(50),
            "DJANGO_ALLOWED_HOSTS": host,
            "DJANGO_CSRF_TRUSTED_ORIGINS": f"https://{host}",
            "DJANGO_DB_PATH": str(database),
            "DJANGO_MEDIA_ROOT": str(data / "files"),
        }, indent=1))
    env = {**os.environ, **json.loads(config.read_text()), "PYTHONPATH": str(packages)}
    env.pop("DJANGO_DEBUG", None)

    def manage(*command):
        subprocess.run([sys.executable, str(CODE / "manage.py"), *command], check=True, env=env)

    fresh = not database.exists()
    manage("migrate", "-v0")
    manage("collectstatic", "--noinput", "-v0")
    if fresh:
        try:
            manage("load_demo")
        except subprocess.CalledProcessError:
            database.unlink()  # so that running this again starts clean
            raise

    if MARK not in wsgi.read_text():
        shutil.copy(wsgi, data / "original_wsgi.py")
    wsgi.write_text(WSGI.format(code=str(CODE), packages=str(packages), config=str(config)))

    print(f"\nReady. On the Web tab press Reload, then open https://{host}")
    if fresh:
        print("Write down the password above. It is not shown again.")


if __name__ == "__main__":
    main()
