import sys
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "Dataset" / "loghub"
REVISION = "dd61d0952749ee7963bde24220d1be5ede023033"
BASE_URL = f"https://raw.githubusercontent.com/logpai/loghub/{REVISION}"
FILES = {
    "OpenSSH_2k.log": f"{BASE_URL}/OpenSSH/OpenSSH_2k.log",
    "LOGHUB_LICENSE.txt": f"{BASE_URL}/LICENSE",
}


def download_file(name, url):
    request = Request(url, headers={"User-Agent": "OpenSearch-Demo dataset setup"})
    try:
        with urlopen(request, timeout=30) as response:
            content = response.read()
    except URLError as error:
        raise RuntimeError(f"Could not download {name}: {error}") from error

    if not content:
        raise RuntimeError(f"Downloaded {name} is empty.")
    if name == "OpenSSH_2k.log":
        lines = content.splitlines()
        if len(lines) != 2000:
            raise RuntimeError(
                f"Expected 2,000 OpenSSH log lines, received {len(lines)}."
            )
    (OUTPUT / name).write_bytes(content)
    print(f"Downloaded {name} ({len(content):,} bytes).")


def main():
    try:
        OUTPUT.mkdir(parents=True, exist_ok=True)
        for name, url in FILES.items():
            download_file(name, url)
    except (OSError, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(f"LogHub data and its license notice are in {OUTPUT}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
