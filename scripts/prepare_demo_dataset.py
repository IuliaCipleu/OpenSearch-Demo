import argparse
import csv
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "Dataset"
DEFAULT_OUTPUT = DATASET / "demo_sample"
SOURCES = {
    "iot": Path("telemtry_data/IoT_filtered_normal/IoT_normal_fridge_1.csv"),
    "linux": Path(
        "Linux_data/Linux_data/Original_Linux_dataset/normal/"
        "atop-normal-files/Ubuntu14_normal_disk_1.txt"
    ),
    "network": Path(
        "network_data/network_data/Network_dataset_Bro/normal_attack_Bro/"
        "normal_backdoor/conn.log"
    ),
    "windows": Path("windows_data/Windows_filtered-normal/win10_normal_2.csv"),
    "openssh": Path("loghub/OpenSSH_2k.log"),
}


def parse_iot_timestamp(date_value, time_value):
    value = f"{date_value.strip()} {time_value.strip()}"
    for date_format in ("%d %b %Y %H:%M:%S", "%d-%b-%y %H:%M:%S"):
        try:
            return (
                datetime.strptime(value, date_format)
                .replace(tzinfo=timezone.utc)
                .isoformat()
                .replace("+00:00", "Z")
            )
        except ValueError:
            pass
    raise ValueError(f"Unsupported IoT timestamp: {value!r}")


def parse_number(value):
    value = value.strip()
    if not value:
        return None
    try:
        number = float(value)
    except ValueError:
        return value
    return int(number) if number.is_integer() else number


def make_document(family, source_file, original):
    return {
        "source": {"family": family, "file": source_file},
        "event": {"original": original},
        "message": original,
    }


def prepare_iot(path, source_file, limit):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, skipinitialspace=True)
        if not reader.fieldnames or not {"Date", "Time"}.issubset(
            {name.strip() for name in reader.fieldnames if name}
        ):
            raise ValueError("IoT CSV must have Date and Time columns.")

        documents = []
        for row_number, row in enumerate(reader, start=2):
            if not any(value and value.strip() for value in row.values() if value):
                continue
            fields = {
                key.strip(): value or ""
                for key, value in row.items()
                if key and key.strip()
            }
            date_value = fields.pop("Date", None)
            time_value = fields.pop("Time", None)
            if date_value is None or time_value is None:
                raise ValueError(f"IoT CSV row {row_number} has no Date/Time.")

            document = make_document(
                "iot",
                source_file,
                json.dumps(row, ensure_ascii=False, separators=(",", ":")),
            )
            document["@timestamp"] = parse_iot_timestamp(date_value, time_value)
            document["device"] = "fridge_1"
            document["telemetry"] = {
                key: value
                for key, raw_value in fields.items()
                if (value := parse_number(raw_value)) is not None
            }
            documents.append(document)
            if len(documents) == limit:
                break
    return documents


def prepare_linux(path, source_file, limit):
    documents = []
    with path.open(encoding="utf-8-sig", errors="replace") as stream:
        for line in stream:
            original = line.rstrip("\r\n")
            if not original.strip():
                continue
            document = make_document("linux", source_file, original)
            document["linux"] = {
                "record_type": "disk",
                "values": original.split("\t"),
            }
            documents.append(document)
            if len(documents) == limit:
                break
    return documents


def zeek_value(value, type_name):
    if value in {"-", "(empty)"}:
        return None
    if type_name in {"count", "port"}:
        try:
            return int(value)
        except ValueError:
            return value
    if type_name in {"time", "interval"}:
        try:
            return float(value)
        except ValueError:
            return value
    if type_name == "bool":
        if value == "T":
            return True
        if value == "F":
            return False
    return value


def prepare_network(path, source_file, limit):
    separator = "\t"
    fields = None
    types = None
    documents = []

    with path.open(encoding="utf-8-sig", errors="replace") as stream:
        for line in stream:
            original = line.rstrip("\r\n")
            if original.startswith("#separator "):
                separator_value = original.partition(" ")[2]
                if separator_value == r"\x09":
                    separator = "\t"
                elif separator_value == r"\x20":
                    separator = " "
                continue
            if original.startswith("#fields"):
                fields = original.split(separator)[1:]
                continue
            if original.startswith("#types"):
                types = original.split(separator)[1:]
                continue
            if not original or original.startswith("#"):
                continue
            if not fields or not types or len(fields) != len(types):
                raise ValueError("Zeek log is missing a valid #fields/#types header.")

            values = original.split(separator)
            if len(values) != len(fields):
                raise ValueError("Zeek record does not match its #fields header.")
            parsed = {
                name: zeek_value(value, type_name)
                for name, value, type_name in zip(fields, values, types)
            }
            document = make_document("network", source_file, original)
            timestamp = parsed.get("ts")
            if isinstance(timestamp, float):
                document["@timestamp"] = (
                    datetime.fromtimestamp(timestamp, tz=timezone.utc)
                    .isoformat()
                    .replace("+00:00", "Z")
                )
            document["network"] = parsed
            documents.append(document)
            if len(documents) == limit:
                break
    return documents


def prepare_windows(path, source_file, limit):
    documents = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream)
        headers = next(reader, None)
        if not headers or len(headers) < 2:
            raise ValueError("Windows PerfMon CSV has no usable header.")

        for row_number, row in enumerate(reader, start=2):
            if not row or not any(value.strip() for value in row):
                continue
            if len(row) != len(headers):
                raise ValueError(
                    f"Windows CSV row {row_number} has {len(row)} values; "
                    f"expected {len(headers)}."
                )
            original = json.dumps(row, ensure_ascii=False, separators=(",", ":"))
            document = make_document("windows", source_file, original)
            try:
                local_timestamp = datetime.strptime(
                    row[0].strip(), "%m/%d/%Y %H:%M:%S.%f"
                ).isoformat()
            except ValueError as error:
                raise ValueError(
                    f"Unsupported Windows timestamp on row {row_number}: {row[0]!r}"
                ) from error
            document["source"]["timestamp_local"] = local_timestamp
            metrics = []
            for name, raw_value in zip(headers[1:], row[1:]):
                value = parse_number(raw_value)
                if isinstance(value, (int, float)):
                    metrics.append({"name": name, "value": value})
            document["metrics"] = metrics
            documents.append(document)
            if len(documents) == limit:
                break
    return documents


def prepare_openssh(path, source_file, limit):
    pattern = re.compile(
        r"^(?P<timestamp>[A-Z][a-z]{2}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2})"
        r"\s+(?P<host>\S+)\s+(?P<process>[\w./-]+)"
        r"(?:\[(?P<pid>\d+)\])?:\s*(?P<message>.*)$"
    )
    documents = []
    with path.open(encoding="utf-8-sig", errors="replace") as stream:
        for line_number, line in enumerate(stream, start=1):
            original = line.rstrip("\r\n")
            if not original:
                continue
            match = pattern.match(original)
            if not match:
                raise ValueError(f"Unrecognized OpenSSH record on line {line_number}.")
            document = make_document("openssh", source_file, original)
            document["message"] = match.group("message")
            document["host"] = {"name": match.group("host")}
            document["process"] = {"name": match.group("process")}
            if match.group("pid"):
                document["process"]["pid"] = int(match.group("pid"))
            document["source"]["timestamp_local"] = match.group("timestamp")
            documents.append(document)
            if len(documents) == limit:
                break
    return documents


PREPARERS = {
    "iot": prepare_iot,
    "linux": prepare_linux,
    "network": prepare_network,
    "windows": prepare_windows,
    "openssh": prepare_openssh,
}

RAW_EXTENSIONS = {
    "iot": ".csv",
    "linux": ".txt",
    "network": ".log",
    "windows": ".csv",
    "openssh": ".log",
}


def write_raw_sample(family, path, output, limit):
    destination = output / f"{family}{RAW_EXTENSIONS[family]}"
    if family in {"iot", "windows"}:
        with path.open(encoding="utf-8-sig", newline="") as source:
            reader = csv.reader(source)
            header = next(reader, None)
            if not header:
                raise ValueError(f"{family} CSV has no header.")
            with destination.open("w", encoding="utf-8", newline="") as target:
                writer = csv.writer(target, lineterminator="\n")
                writer.writerow(header)
                count = 0
                for row in reader:
                    if not row or not any(value.strip() for value in row):
                        continue
                    writer.writerow(row)
                    count += 1
                    if count == limit:
                        break
    elif family == "linux":
        count = 0
        with path.open(encoding="utf-8-sig", errors="replace") as source:
            with destination.open("w", encoding="utf-8", newline="\n") as target:
                for line in source:
                    if not line.strip():
                        continue
                    target.write(line.rstrip("\r\n") + "\n")
                    count += 1
                    if count == limit:
                        break
    elif family == "network":
        count = 0
        started_records = False
        with path.open(encoding="utf-8-sig", errors="replace") as source:
            with destination.open("w", encoding="utf-8", newline="\n") as target:
                for line in source:
                    if line.startswith("#") and not started_records:
                        target.write(line.rstrip("\r\n") + "\n")
                        continue
                    if not line.strip() or line.startswith("#"):
                        continue
                    started_records = True
                    target.write(line.rstrip("\r\n") + "\n")
                    count += 1
                    if count == limit:
                        break
    else:
        count = 0
        with path.open(encoding="utf-8-sig", errors="replace") as source:
            with destination.open("w", encoding="utf-8", newline="\n") as target:
                for line in source:
                    if not line.strip():
                        continue
                    target.write(line.rstrip("\r\n") + "\n")
                    count += 1
                    if count == limit:
                        break

    if count == 0:
        raise ValueError(f"No raw records were written for {family}.")
    return destination, count


def sample_manifest(output, limit):
    source_files = {}
    records = {}
    raw_samples = {}
    for family in SOURCES:
        ndjson_path = output / f"{family}.ndjson"
        if not ndjson_path.is_file():
            continue
        count = 0
        with ndjson_path.open(encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, start=1):
                if not line.strip():
                    continue
                document = json.loads(line)
                if count == 0:
                    source_file = document.get("source", {}).get("file")
                    if not source_file:
                        raise ValueError(
                            f"{ndjson_path} record {line_number} has no source.file."
                        )
                    source_files[family] = source_file
                count += 1
        if count:
            records[family] = count
            raw_path = output / f"{family}{RAW_EXTENSIONS[family]}"
            if raw_path.is_file():
                raw_samples[family] = raw_path.name

    families = set(records)
    notes = ["Source files were read only; this script does not delete or modify them."]
    if "iot" in families or "network" in families:
        notes.append("No attack labels were inferred from filenames or folders.")
    if "linux" in families:
        notes.append(
            "Linux text records do not include timestamps in the source sample."
        )
    if "windows" in families:
        notes.append(
            "Windows timestamps are retained as recorded; the source timezone "
            "is not normalized."
        )
    if "linux" in families or "network" in families:
        notes.append(
            "Linux .txt and Zeek .log samples are structured records, not prose."
        )
    if "openssh" in families:
        notes.extend(
            [
                "The OpenSSH sample contains natural-language authentication log "
                "messages; its source timestamp has no year or timezone.",
                "The OpenSSH records come from LogHub and require its license "
                "notice and citation when redistributed.",
            ]
        )

    return {
        "sample_limit_per_source": limit,
        "source_files": source_files,
        "records": records,
        "raw_samples": raw_samples,
        "notes": notes,
    }


def prepare(output, limit, families=None):
    requested_families = families is not None
    families = families or list(SOURCES)
    license_path = DATASET / "loghub" / "LOGHUB_LICENSE.txt"
    if "openssh" in families and not license_path.is_file():
        raise FileNotFoundError(
            "LogHub license notice is missing. Run "
            "'python scripts/download_loghub_openssh.py' first."
        )
    output.mkdir(parents=True, exist_ok=True)
    for family in families:
        relative_path = SOURCES[family]
        path = DATASET / relative_path
        if not path.is_file():
            if requested_families:
                raise FileNotFoundError(f"Required source file not found: {path}")
            print(f"Skipping {family}: source file not found at {path}")
            continue
        source_file = relative_path.as_posix()
        documents = PREPARERS[family](path, source_file, limit)
        if not documents:
            raise ValueError(f"No records were read from {source_file}")
        raw_path, raw_count = write_raw_sample(family, path, output, limit)
        if raw_count != len(documents):
            raise ValueError(
                f"Raw sample for {family} has {raw_count} rows, but its "
                f"OpenSearch sample has {len(documents)} records."
            )
        destination = output / f"{family}.ndjson"
        with destination.open("w", encoding="utf-8", newline="\n") as stream:
            for document in documents:
                stream.write(json.dumps(document, ensure_ascii=False) + "\n")
        print(f"Wrote {raw_count} raw text records to {raw_path}")
        print(f"Wrote {len(documents)} {family} records to {destination}")

    if "openssh" in families or (output / "openssh.ndjson").is_file():
        (output / "LOGHUB_LICENSE.txt").write_bytes(license_path.read_bytes())

    manifest = sample_manifest(output, limit)
    (output / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote sample manifest to {output / 'manifest.json'}")


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Create small normalized OpenSearch demo samples without changing "
            "or deleting the source datasets."
        )
    )
    parser.add_argument(
        "--records",
        type=int,
        default=100,
        help="Maximum records per source (default: 100)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="Output directory (must be inside Dataset/)",
    )
    parser.add_argument(
        "--only",
        nargs="+",
        choices=tuple(SOURCES),
        help="Prepare only the selected source families",
    )
    args = parser.parse_args()

    try:
        if args.records < 1:
            raise ValueError("--records must be at least 1.")
        output = args.output.resolve()
        if not output.is_relative_to(DATASET.resolve()) or output == DATASET.resolve():
            raise ValueError("--output must be a subdirectory of Dataset/.")
        prepare(output, args.records, args.only)
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
