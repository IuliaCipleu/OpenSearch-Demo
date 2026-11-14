import argparse
import base64
import csv
import json
import os
import re
import ssl
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CSV = (
    ROOT
    / "Dataset"
    / "telemtry_data"
    / "IoT_filtered_normal"
    / "IoT_normal_fridge_1.csv"
)
DEFAULT_INDEX = "iot-telemetry"
DEFAULT_NDJSON_INDEX = "openssh-logs"
DEFAULT_UNIFIED_INDEX = "security-events"
DEFAULT_SAMPLE_DIRECTORY = ROOT / "Dataset" / "demo_sample"
BATCH_SIZE = 500
STARTUP_TIMEOUT = 90

OPENSEARCH_LOG_MAPPING = {
    "mappings": {
        "properties": {
            "@timestamp": {"type": "date"},
            "message": {"type": "text"},
            "event": {
                "properties": {
                    "original": {"type": "text"},
                }
            },
            "source": {
                "properties": {
                    "family": {"type": "keyword"},
                    "file": {"type": "keyword"},
                    "timestamp_local": {"type": "keyword"},
                }
            },
            "location": {"type": "keyword"},
            "location_label": {"type": "keyword"},
            "category": {"type": "keyword"},
            "temperature_c": {"type": "double"},
            "humidity_pct": {"type": "double"},
            "dew_point_c": {"type": "double"},
            "absolute_humidity_g_m3": {"type": "double"},
            "temperature_band": {"type": "keyword"},
            "humidity_band": {"type": "keyword"},
            "synthetic_text": {"type": "boolean"},
            "host": {"properties": {"name": {"type": "keyword"}}},
            "process": {
                "properties": {
                    "name": {"type": "keyword"},
                    "pid": {"type": "long"},
                }
            },
            "metrics": {
                "properties": {
                    "name": {"type": "keyword"},
                    "value": {"type": "double"},
                }
            },
        }
    }
}


class OpenSearchUnavailableError(RuntimeError):
    pass


def load_password():
    password = os.environ.get("OPENSEARCH_INITIAL_ADMIN_PASSWORD")
    if password:
        return password

    env_file = ROOT / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition("=")
            if separator and key.strip() == "OPENSEARCH_INITIAL_ADMIN_PASSWORD":
                password = value.strip().strip("\"'")
                if password:
                    return password

    raise ValueError(
        "Set OPENSEARCH_INITIAL_ADMIN_PASSWORD or add it to the project .env file."
    )


def parse_timestamp(date_value, time_value):
    value = f"{date_value.strip()} {time_value.strip()}"
    for date_format in ("%d %b %Y %H:%M:%S", "%d-%b-%y %H:%M:%S"):
        try:
            return datetime.strptime(value, date_format).isoformat()
        except ValueError:
            pass
    raise ValueError(f"Unsupported Date/Time value: {value!r}")


def parse_value(value):
    value = value.strip()
    if not value:
        return None

    if re.fullmatch(r"[+-]?\d+", value):
        try:
            return int(value)
        except ValueError:
            pass

    try:
        return float(value)
    except ValueError:
        return value


def normalize_row(row, source_file, device):
    fields = {key.strip(): value for key, value in row.items() if key and key.strip()}
    date_value = fields.pop("Date", None)
    time_value = fields.pop("Time", None)
    if date_value is None or time_value is None:
        raise ValueError("CSV must contain Date and Time columns.")

    telemetry = {}
    for key, value in fields.items():
        parsed = parse_value(value or "")
        if parsed is not None:
            telemetry[key] = parsed

    return {
        "@timestamp": parse_timestamp(date_value, time_value),
        "device": device,
        "label": "normal",
        "source_file": source_file,
        "telemetry": telemetry,
    }


def request_opensearch(
    url, path, method, username, password, body=None, insecure=False
):
    data = None
    headers = {}
    if body is not None:
        data = (
            body.encode("utf-8") if isinstance(body, str) else json.dumps(body).encode()
        )
        headers["Content-Type"] = (
            "application/x-ndjson" if isinstance(body, str) else "application/json"
        )

    request = Request(
        f"{url.rstrip('/')}{path}", data=data, headers=headers, method=method
    )
    request.add_header(
        "Authorization",
        "Basic "
        + base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii"),
    )
    context = (
        ssl._create_unverified_context() if insecure else ssl.create_default_context()
    )

    try:
        with urlopen(request, context=context, timeout=30) as response:
            content = response.read().decode("utf-8")
            return response.status, json.loads(content) if content else None
    except HTTPError as error:
        content = error.read().decode("utf-8", errors="replace")
        if error.code == 404:
            return error.code, None
        if error.code == 503:
            raise OpenSearchUnavailableError(
                f"OpenSearch returned HTTP 503: {content or error.reason}"
            ) from error
        raise RuntimeError(
            f"OpenSearch returned HTTP {error.code}: {content}"
        ) from error
    except URLError as error:
        raise OpenSearchUnavailableError(
            f"Could not connect to OpenSearch: {error.reason}"
        ) from error


def wait_for_cluster(url, username, password, insecure):
    deadline = time.monotonic() + STARTUP_TIMEOUT
    last_error = None
    waiting_reported = False

    while time.monotonic() < deadline:
        try:
            _, health = request_opensearch(
                url,
                "/_cluster/health?wait_for_status=yellow&timeout=5s",
                "GET",
                username,
                password,
                insecure=insecure,
            )
            if (
                health
                and not health.get("timed_out")
                and health.get("status")
                in {
                    "yellow",
                    "green",
                }
            ):
                return
            last_error = "cluster has not reached yellow health yet"
        except OpenSearchUnavailableError as error:
            last_error = str(error)

        if not waiting_reported:
            print("Waiting for OpenSearch to become ready...")
            waiting_reported = True
        time.sleep(2)

    raise RuntimeError(
        f"OpenSearch did not become ready within {STARTUP_TIMEOUT} seconds: "
        f"{last_error or 'no health response'}"
    )


def ensure_index(url, index, username, password, insecure, mapping=None):
    status, _ = request_opensearch(
        url, f"/{index}", "HEAD", username, password, insecure=insecure
    )
    if status == 200:
        print(f"Using existing index: {index}")
        return

    if mapping is None:
        mapping = {
            "mappings": {
                "properties": {
                    "@timestamp": {"type": "date"},
                    "device": {"type": "keyword"},
                    "label": {"type": "keyword"},
                    "source_file": {"type": "keyword"},
                    "telemetry": {"type": "object", "dynamic": True},
                }
            }
        }
    request_opensearch(url, f"/{index}", "PUT", username, password, mapping, insecure)
    print(f"Created index: {index}")


def bulk_index(url, index, documents, username, password, insecure):
    lines = []
    for document in documents:
        lines.append(json.dumps({"index": {"_index": index}}))
        lines.append(json.dumps(document, separators=(",", ":")))
    _, result = request_opensearch(
        url,
        "/_bulk",
        "POST",
        username,
        password,
        "\n".join(lines) + "\n",
        insecure,
    )
    if result.get("errors"):
        failures = [
            item.get("index", {}).get("error")
            for item in result.get("items", [])
            if item.get("index", {}).get("error")
        ]
        raise RuntimeError(f"Bulk indexing failed: {json.dumps(failures[:3])}")
    return len(documents)


def ingest(csv_path, url, index, username, password, insecure, limit):
    source_file = csv_path.name
    device = re.sub(r"^IoT_normal_", "", csv_path.stem)
    total = 0
    batch = []

    wait_for_cluster(url, username, password, insecure)
    ensure_index(url, index, username, password, insecure)
    with csv_path.open("r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file, skipinitialspace=True)
        if not reader.fieldnames or not {"Date", "Time"}.issubset(
            {name.strip() for name in reader.fieldnames if name}
        ):
            raise ValueError("CSV must have Date and Time columns in its header.")

        for row_number, row in enumerate(reader, start=2):
            if not any(value and value.strip() for value in row.values() if value):
                continue
            try:
                batch.append(normalize_row(row, source_file, device))
            except ValueError as error:
                raise ValueError(f"Invalid CSV row {row_number}: {error}") from error

            if len(batch) == BATCH_SIZE or (limit and total + len(batch) >= limit):
                total += bulk_index(url, index, batch, username, password, insecure)
                batch.clear()
                if limit and total >= limit:
                    break

    if batch:
        total += bulk_index(url, index, batch, username, password, insecure)
    print(f"Indexed {total} documents into {index} from {csv_path.name}.")


def ingest_ndjson(path, url, index, username, password, insecure, limit):
    ingest_ndjson_files([path], url, index, username, password, insecure, limit)


def load_sample_files(directory):
    manifest_path = directory / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError(
            f"Sample manifest not found: {manifest_path}. "
            "Run scripts/prepare_demo_dataset.py first."
        )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Invalid sample manifest {manifest_path}: {error.msg}"
        ) from error

    records = manifest.get("records")
    if not isinstance(records, dict) or not records:
        raise ValueError(f"Sample manifest has no records list: {manifest_path}")

    paths = []
    for family in records:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", family):
            raise ValueError(f"Invalid source family in sample manifest: {family!r}")
        path = directory / f"{family}.ndjson"
        if not path.is_file():
            raise ValueError(
                f"Sample for {family!r} is missing: {path}. "
                "Run scripts/prepare_demo_dataset.py to regenerate it."
            )
        paths.append(path)
    return paths


def ingest_ndjson_files(paths, url, index, username, password, insecure, limit):
    wait_for_cluster(url, username, password, insecure)
    ensure_index(
        url,
        index,
        username,
        password,
        insecure,
        mapping=OPENSEARCH_LOG_MAPPING,
    )
    total = 0
    for path in paths:
        indexed = 0
        batch = []
        with path.open("r", encoding="utf-8-sig") as file:
            for line_number, line in enumerate(file, start=1):
                if not line.strip():
                    continue
                try:
                    document = json.loads(line)
                except json.JSONDecodeError as error:
                    raise ValueError(
                        f"Invalid NDJSON in {path.name} on line "
                        f"{line_number}: {error.msg}"
                    ) from error
                if not isinstance(document, dict) or not isinstance(
                    document.get("message"), str
                ):
                    raise ValueError(
                        f"{path.name} line {line_number} must be an object "
                        "with a text message."
                    )
                batch.append(document)

                if len(batch) == BATCH_SIZE or (
                    limit and indexed + len(batch) >= limit
                ):
                    indexed += bulk_index(
                        url, index, batch, username, password, insecure
                    )
                    batch.clear()
                    if limit and indexed >= limit:
                        break

        if batch:
            indexed += bulk_index(url, index, batch, username, password, insecure)
        total += indexed
        print(f"Indexed {indexed} documents from {path.name}.")
    print(f"Indexed {total} documents into {index} in total.")


def main():
    parser = argparse.ArgumentParser(
        description="Load IoT CSV or prepared event samples into local OpenSearch."
    )
    input_group = parser.add_mutually_exclusive_group()
    input_group.add_argument("--csv", type=Path, help="CSV file to load")
    input_group.add_argument(
        "--ndjson", type=Path, help="Prepared NDJSON file with text message fields"
    )
    input_group.add_argument(
        "--all-samples",
        action="store_true",
        help="Load every prepared source into one shared index",
    )
    parser.add_argument("--index", help="OpenSearch index name")
    parser.add_argument(
        "--url", default="https://localhost:9200", help="OpenSearch URL"
    )
    parser.add_argument("--user", default="admin", help="OpenSearch username")
    parser.add_argument(
        "--limit",
        type=int,
        default=1000,
        help="Maximum number of rows to import (0 imports every row)",
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="Skip TLS certificate verification (for the local demo certificate only)",
    )
    args = parser.parse_args()

    try:
        csv_path = args.csv or DEFAULT_CSV
        if args.all_samples:
            sample_paths = load_sample_files(DEFAULT_SAMPLE_DIRECTORY)
            index = args.index or DEFAULT_UNIFIED_INDEX
        elif args.ndjson is not None:
            sample_paths = [args.ndjson]
            index = args.index or DEFAULT_NDJSON_INDEX
        else:
            sample_paths = []
            index = args.index or DEFAULT_INDEX
            if not csv_path.is_file():
                raise ValueError(f"Input file not found: {csv_path}")
        for source in sample_paths:
            if not source.is_file():
                raise ValueError(f"Input file not found: {source}")
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", index):
            raise ValueError(
                "Index name must use lowercase letters, digits, '.', '_' or '-'."
            )
        if args.limit < 0:
            raise ValueError("--limit must be zero or a positive number.")
        password = load_password()
        if sample_paths:
            ingest_ndjson_files(
                sample_paths,
                args.url,
                index,
                args.user,
                password,
                args.insecure,
                args.limit,
            )
        else:
            ingest(
                csv_path,
                args.url,
                index,
                args.user,
                password,
                args.insecure,
                args.limit,
            )
    except (OSError, RuntimeError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
