# OpenSearch-Demo

A small OpenSearch demo for exploring IoT telemetry. The first ingestion example
loads a normal fridge sensor CSV into an `iot-telemetry` index.

## Prepare a representative sample from all four datasets

The repository includes IoT, Linux, network, and Windows data in different
formats. To make a small sample for exploring a shared OpenSearch document
shape, run:

```powershell
python scripts\prepare_demo_dataset.py
```

The script writes up to 100 records per source to `Dataset/demo_sample/` in two
forms: original-format excerpts (`iot.csv`, `linux.txt`, `network.log`, and
`windows.csv`) and OpenSearch-ready NDJSON (`iot.ndjson`, `linux.ndjson`,
`network.ndjson`, and `windows.ndjson`), plus a manifest. The source files are
not modified or deleted. Increase the sample size with `--records 500`.

The output keeps each raw record in `event.original`/`message`, adds common
source metadata, parses available timestamps, and extracts a few useful fields.
The Linux source has no timestamp; Windows timestamps are kept as
`source.timestamp_local` without timezone conversion. No attack labels are
inferred. Inspect the manifest and verify any labels against the dataset
documentation before using the sample for comparisons.
The Linux `.txt` and Zeek `.log` files are raw, human-readable structured text,
not prose; the available samples do not appear to include free-form text logs.

## Start the services

You need Docker Desktop running. Set `OPENSEARCH_INITIAL_ADMIN_PASSWORD` in the
local `.env` file; OpenSearch 2.12 and later requires a demo admin password.
Keep `.env` private and do not commit it.

From the repository folder in PowerShell:

```powershell
docker compose up -d
docker compose ps
```

Wait until both OpenSearch nodes and Dashboards show as running before continuing.
The importer also checks cluster health and waits up to 90 seconds for OpenSearch
to become ready; if it is still starting after that, check
`docker compose logs opensearch-node1 opensearch-node2`.

## Load the sample data

The importer uses only Python's standard library. It reads the password from
the environment or the local `.env` file and loads
the first 1,000 rows of `Dataset/telemtry_data/IoT_filtered_normal/IoT_normal_fridge_1.csv`
by default. Run:

```powershell
python scripts\ingest_iot_csv.py --insecure
```

`--insecure` is needed for the self-signed TLS certificate in this local demo.
Use it only when connecting to this local OpenSearch instance. To load another
CSV with the same `Date` and `Time` columns, pass `--csv "path\to\file.csv"`.
Use `--limit 0` to import every row in the selected CSV. The initial importer
is scoped to normal telemetry; attack dataset formats and labels are not
normalized yet.

The index has an explicit mapping for timestamp, device, label, and source file;
CSV sensor columns are stored under `telemetry` and dynamically mapped. Source
timestamps do not specify a timezone, so OpenSearch interprets them as UTC.

## Explore in OpenSearch Dashboards

Open [http://localhost:5601](http://localhost:5601) and sign in with username
`admin` and the password from `.env`. Then:

1. Open **Management → Dashboards Management → Index patterns** (or **Data
   views**, depending on the Dashboards version) and create a data view named
   `iot-telemetry*`.
2. Select `@timestamp` as the time field.
3. Open **Discover**, select the new data view, and inspect the imported rows.
   Filter by `device: fridge_1` or `label: normal`.

The importer can be run again; documents are appended to the index. To start
over, delete `iot-telemetry` from Dashboards' Dev Tools with
`DELETE /iot-telemetry`, then run the importer again. This removes the indexed
demo data.