import csv
import json
import math
import os
import shutil
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIRECTORY = ROOT / "Dataset" / "uci_appliances_energy"
ARCHIVE_PATH = OUTPUT_DIRECTORY / "uci_appliances_energy.zip"
CSV_PATH = OUTPUT_DIRECTORY / "energydata_complete.csv"
NDJSON_PATH = OUTPUT_DIRECTORY / "appliances_energy.ndjson"
LOCATION_NDJSON_PATH = OUTPUT_DIRECTORY / "location_readings.ndjson"
MANIFEST_PATH = OUTPUT_DIRECTORY / "manifest.json"
ATTRIBUTION_PATH = OUTPUT_DIRECTORY / "ATTRIBUTION.txt"
DATASET_URL = (
    "https://archive.ics.uci.edu/static/public/374/" "appliances+energy+prediction.zip"
)
DATASET_PAGE = "https://archive.ics.uci.edu/dataset/374/appliances+energy+prediction"
EXPECTED_CSV = "energydata_complete.csv"
REQUIRED_FIELDS = {"date", "Appliances", "lights"}
SENSOR_LOCATIONS = (
    {
        "id": "kitchen",
        "label": "Kitchen",
        "category": "indoor",
        "temperature_field": "T1",
        "humidity_field": "RH_1",
    },
    {
        "id": "living_room",
        "label": "Living room",
        "category": "indoor",
        "temperature_field": "T2",
        "humidity_field": "RH_2",
    },
    {
        "id": "laundry_room",
        "label": "Laundry room",
        "category": "indoor",
        "temperature_field": "T3",
        "humidity_field": "RH_3",
    },
    {
        "id": "office",
        "label": "Office",
        "category": "indoor",
        "temperature_field": "T4",
        "humidity_field": "RH_4",
    },
    {
        "id": "bathroom",
        "label": "Bathroom",
        "category": "indoor",
        "temperature_field": "T5",
        "humidity_field": "RH_5",
    },
    {
        "id": "outdoor_north_side",
        "label": "Outdoor north-side sensor",
        "category": "outdoor",
        "temperature_field": "T6",
        "humidity_field": "RH_6",
    },
    {
        "id": "ironing_room",
        "label": "Ironing room",
        "category": "indoor",
        "temperature_field": "T7",
        "humidity_field": "RH_7",
    },
    {
        "id": "teenager_room",
        "label": "Teenager room",
        "category": "indoor",
        "temperature_field": "T8",
        "humidity_field": "RH_8",
    },
    {
        "id": "parents_room",
        "label": "Parents' room",
        "category": "indoor",
        "temperature_field": "T9",
        "humidity_field": "RH_9",
    },
    {
        "id": "weather_station",
        "label": "Weather station",
        "category": "outdoor",
        "temperature_field": "T_out",
        "humidity_field": "RH_out",
    },
)
REQUIRED_FIELDS.update(
    field
    for location in SENSOR_LOCATIONS
    for field in (location["temperature_field"], location["humidity_field"])
)
MESSAGE_TEMPLATES = (
    "At {time}, appliances used {appliances} Wh and lights used {lights} Wh. "
    "The {location} sensor recorded {temperature} °C with "
    "{humidity}% relative humidity.",
    "The {time} entry lists {appliances} Wh of appliance energy and "
    "{lights} Wh of lighting. In the {location}, temperature was "
    "{temperature} °C and relative humidity was {humidity}%.",
    "For {time}, the energy readings were {appliances} Wh for appliances "
    "and {lights} Wh for lights; the {location} reading was "
    "{temperature} °C at {humidity}% humidity.",
    "Sensor summary ({time}): {location} measured {temperature} °C and "
    "{humidity}% relative humidity. Energy use: appliances {appliances} Wh, "
    "lights {lights} Wh.",
)
LOCATION_MESSAGE_TEMPLATES = (
    "At {time}, the {location} sensor recorded {temperature} °C and "
    "{humidity}% relative humidity.",
    "The {time} reading for {location}: temperature {temperature} °C; "
    "relative humidity {humidity}%.",
    "Sensor report for {location} at {time}: {temperature} °C with "
    "{humidity}% humidity.",
    "At {time}, conditions at {location} were {temperature} °C and "
    "{humidity}% relative humidity.",
)
TEMPERATURE_BANDS = (
    (18.0, "below_18_c"),
    (25.0, "18_to_25_c"),
    (float("inf"), "25_c_or_above"),
)
HUMIDITY_BANDS = (
    (30.0, "below_30_pct"),
    (60.0, "30_to_60_pct"),
    (float("inf"), "60_pct_or_above"),
)


def download_archive():
    if ARCHIVE_PATH.is_file() and zipfile.is_zipfile(ARCHIVE_PATH):
        return

    OUTPUT_DIRECTORY.mkdir(parents=True, exist_ok=True)
    request = Request(DATASET_URL, headers={"User-Agent": "OpenSearch-Demo/1.0"})
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=OUTPUT_DIRECTORY, prefix="uci-download-", suffix=".tmp", delete=False
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            with urlopen(request, timeout=60) as response:
                shutil.copyfileobj(response, temporary_file)
        if not zipfile.is_zipfile(temporary_path):
            raise ValueError("The UCI download was not a valid ZIP archive.")
        os.replace(temporary_path, ARCHIVE_PATH)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def locate_csv(archive):
    members = [
        name for name in archive.namelist() if PurePosixPath(name).name == EXPECTED_CSV
    ]
    if len(members) != 1:
        raise ValueError(
            f"Expected exactly one {EXPECTED_CSV} in the UCI archive; "
            f"found {len(members)}."
        )
    return members[0]


def parse_number(value, field_name, row_number):
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(
            f"Invalid number for {field_name} on CSV row {row_number}: {value!r}"
        ) from error
    if not math.isfinite(number):
        raise ValueError(f"Non-finite number for {field_name} on CSV row {row_number}.")
    return int(number) if number.is_integer() else number


def derive_location_metrics(temperature, humidity, row_number):
    if not 0 < humidity <= 100:
        raise ValueError(
            f"Relative humidity must be between 0 and 100 on CSV row "
            f"{row_number}; got {humidity}."
        )

    gamma = math.log(humidity / 100) + (17.62 * temperature) / (243.12 + temperature)
    dew_point = 243.12 * gamma / (17.62 - gamma)
    saturation_vapor_pressure = 6.112 * math.exp(
        (17.67 * temperature) / (temperature + 243.5)
    )
    vapor_pressure = saturation_vapor_pressure * humidity / 100
    absolute_humidity = 216.7 * vapor_pressure / (temperature + 273.15)

    temperature_band = next(
        label for boundary, label in TEMPERATURE_BANDS if temperature < boundary
    )
    humidity_band = next(
        label for boundary, label in HUMIDITY_BANDS if humidity < boundary
    )
    return {
        "dew_point_c": round(dew_point, 2),
        "absolute_humidity_g_m3": round(absolute_humidity, 2),
        "temperature_band": temperature_band,
        "humidity_band": humidity_band,
    }


def make_document(row, row_number):
    try:
        timestamp = datetime.strptime(row["date"], "%Y-%m-%d %H:%M:%S")
    except (KeyError, ValueError) as error:
        raise ValueError(
            f"Invalid timestamp on CSV row {row_number}: {row.get('date')!r}"
        ) from error

    appliances = parse_number(row["Appliances"], "Appliances", row_number)
    lights = parse_number(row["lights"], "lights", row_number)
    telemetry = {
        field: parse_number(value, field, row_number)
        for field, value in row.items()
        if field not in {"date", "Appliances", "lights"}
    }
    location = SENSOR_LOCATIONS[(row_number - 2) % len(SENSOR_LOCATIONS)]
    temperature_field = location["temperature_field"]
    humidity_field = location["humidity_field"]
    template = MESSAGE_TEMPLATES[(row_number - 2) % len(MESSAGE_TEMPLATES)]
    message = template.format(
        time=timestamp.strftime("%Y-%m-%d %H:%M"),
        appliances=appliances,
        lights=lights,
        location=location["label"],
        temperature=telemetry[temperature_field],
        humidity=telemetry[humidity_field],
    )
    return {
        "@timestamp": timestamp.isoformat(),
        "message": message,
        "synthetic_text": True,
        "source": {
            "family": "uci_appliances_energy",
            "file": EXPECTED_CSV,
        },
        "event": {"original": json.dumps(row, separators=(",", ":"))},
        "energy": {
            "appliances_wh": appliances,
            "lights_wh": lights,
        },
        "telemetry": telemetry,
    }


def make_location_document(row, timestamp, location, row_number, location_number):
    temperature_field = location["temperature_field"]
    humidity_field = location["humidity_field"]
    temperature = parse_number(row[temperature_field], temperature_field, row_number)
    humidity = parse_number(row[humidity_field], humidity_field, row_number)
    derived_metrics = derive_location_metrics(temperature, humidity, row_number)
    template = LOCATION_MESSAGE_TEMPLATES[
        (row_number + location_number - 2) % len(LOCATION_MESSAGE_TEMPLATES)
    ]
    message = template.format(
        time=timestamp.strftime("%Y-%m-%d %H:%M"),
        location=location["label"],
        temperature=temperature,
        humidity=humidity,
    )
    location_record = {
        "date": row["date"],
        temperature_field: row[temperature_field],
        humidity_field: row[humidity_field],
    }
    return {
        "@timestamp": timestamp.isoformat(),
        "location": location["id"],
        "location_label": location["label"],
        "category": location["category"],
        "temperature_c": temperature,
        "humidity_pct": humidity,
        **derived_metrics,
        "message": message,
        "synthetic_text": True,
        "source": {
            "family": "uci_location_readings",
            "file": EXPECTED_CSV,
        },
        "event": {"original": json.dumps(location_record, separators=(",", ":"))},
    }


def prepare_dataset():
    download_archive()
    OUTPUT_DIRECTORY.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(ARCHIVE_PATH) as archive:
        csv_member = locate_csv(archive)
        with archive.open(csv_member) as source, CSV_PATH.open("wb") as target:
            shutil.copyfileobj(source, target)

    record_count = 0
    location_record_count = 0
    first_timestamp = None
    last_timestamp = None
    temporary_paths = []
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=OUTPUT_DIRECTORY,
            prefix="appliances-energy-",
            suffix=".tmp",
            delete=False,
        ) as energy_file, tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=OUTPUT_DIRECTORY,
            prefix="location-readings-",
            suffix=".tmp",
            delete=False,
        ) as location_file:
            energy_temp_path = Path(energy_file.name)
            location_temp_path = Path(location_file.name)
            temporary_paths.extend((energy_temp_path, location_temp_path))
            with CSV_PATH.open(encoding="utf-8-sig", newline="") as source:
                reader = csv.DictReader(source)
                if not reader.fieldnames or not REQUIRED_FIELDS.issubset(
                    set(reader.fieldnames)
                ):
                    raise ValueError(
                        f"UCI CSV must contain these fields: "
                        f"{', '.join(sorted(REQUIRED_FIELDS))}."
                    )

                for row_number, row in enumerate(reader, start=2):
                    if None in row or any(value is None for value in row.values()):
                        raise ValueError(
                            f"Malformed CSV row {row_number}: column count mismatch."
                        )
                    document = make_document(row, row_number)
                    energy_file.write(json.dumps(document, ensure_ascii=False) + "\n")
                    timestamp = datetime.fromisoformat(document["@timestamp"])
                    for location_number, location in enumerate(SENSOR_LOCATIONS):
                        location_document = make_location_document(
                            row,
                            timestamp,
                            location,
                            row_number,
                            location_number,
                        )
                        location_file.write(
                            json.dumps(location_document, ensure_ascii=False) + "\n"
                        )
                        location_record_count += 1
                    first_timestamp = first_timestamp or document["@timestamp"]
                    last_timestamp = document["@timestamp"]
                    record_count += 1

        if record_count == 0:
            raise ValueError("The UCI CSV contains no data rows.")
        os.replace(energy_temp_path, NDJSON_PATH)
        os.replace(location_temp_path, LOCATION_NDJSON_PATH)
    finally:
        for temporary_path in temporary_paths:
            if temporary_path.exists():
                temporary_path.unlink()

    manifest = {
        "dataset": "UCI Appliances Energy Prediction",
        "dataset_url": DATASET_PAGE,
        "source_file": EXPECTED_CSV,
        "records": record_count,
        "first_timestamp": first_timestamp,
        "last_timestamp": last_timestamp,
        "timestamp_timezone": "not specified by the source",
        "ndjson_file": NDJSON_PATH.name,
        "location_ndjson_file": LOCATION_NDJSON_PATH.name,
        "location_documents": location_record_count,
        "locations": [
            {
                "location": location["id"],
                "label": location["label"],
                "category": location["category"],
            }
            for location in SENSOR_LOCATIONS
        ],
        "derived_metrics": {
            "dew_point_c": "Magnus approximation from temperature and relative humidity",
            "absolute_humidity_g_m3": (
                "Calculated from temperature and relative humidity"
            ),
            "temperature_band": {
                "below_18_c": "temperature < 18 C",
                "18_to_25_c": "18 C <= temperature < 25 C",
                "25_c_or_above": "temperature >= 25 C",
            },
            "humidity_band": {
                "below_30_pct": "relative humidity < 30%",
                "30_to_60_pct": "30% <= relative humidity < 60%",
                "60_pct_or_above": "relative humidity >= 60%",
            },
        },
        "message_field": "synthetic text generated from source measurements",
    }
    MANIFEST_PATH.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    ATTRIBUTION_PATH.write_text(
        "UCI Appliances Energy Prediction dataset\n"
        "Creator: Luis Candanedo\n"
        "Source: https://doi.org/10.24432/C5VC8G\n"
        "Dataset page: "
        "https://archive.ics.uci.edu/dataset/374/"
        "appliances+energy+prediction\n"
        "License: Creative Commons Attribution 4.0 International (CC BY 4.0)\n"
        "The source does not specify a timezone for its timestamps.\n",
        encoding="utf-8",
    )
    print(f"Prepared {record_count} timestamped records.")
    print(f"CSV: {CSV_PATH}")
    print(f"NDJSON: {NDJSON_PATH}")
    print(
        f"Location readings: {location_record_count} documents "
        f"({len(SENSOR_LOCATIONS)} per source row) in {LOCATION_NDJSON_PATH}"
    )
    print(f"Timestamp range: {first_timestamp} through {last_timestamp}")


def main():
    try:
        prepare_dataset()
    except (OSError, RuntimeError, ValueError, zipfile.BadZipFile) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
