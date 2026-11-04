# OpenSearch-Demo

A small OpenSearch demo for exploring IoT telemetry. The first ingestion example
loads a normal fridge sensor CSV into an `iot-telemetry` index.

## Prepare samples from the local data and free-text logs

The local datasets contain IoT, Linux, network, and Windows data in different
formats. A small LogHub OpenSSH sample adds authentication messages for
full-text searching. Download it and its license notice, then prepare all
available samples:

```powershell
python scripts\download_loghub_openssh.py
python scripts\prepare_demo_dataset.py
```

The script writes up to 100 records per source to `Dataset/demo_sample/` in two
forms: original-format excerpts and OpenSearch-ready NDJSON, plus a manifest.
This includes `openssh.log` and `openssh.ndjson`; the raw SSH lines have messages
such as `Failed password` and `Invalid user`. The source files are not modified
or deleted. Increase the sample size with `--records 500`.
If only the LogHub download is available, prepare just its raw and
OpenSearch-ready samples with
`python scripts\prepare_demo_dataset.py --only openssh`.

The output preserves each full source record in `event.original`; `message`
contains searchable text, and the OpenSSH message is extracted after the `sshd`
prefix. It also adds common source metadata and extracts useful fields.
The Linux source has no timestamp; Windows timestamps are kept as
`source.timestamp_local` without timezone conversion. No attack labels are
inferred. Inspect the manifest and verify any labels against the dataset
documentation before using the sample for comparisons.
The Linux `.txt` and Zeek `.log` files are structured records, not prose.
OpenSSH supplies the natural-language log messages for full-text search; query
the NDJSON `message` field with text such as `Failed password` or `Invalid user`.

To index the prepared OpenSSH records into the `openssh-logs` index:

```powershell
python scripts\ingest_iot_csv.py --ndjson Dataset\demo_sample\openssh.ndjson --insecure
```

In Dashboards **Discover**, select `openssh-logs` (create a data view if needed)
and search the `message` field, for example `message:"Failed password"` or
`message:"Invalid user"`. The default import limit is 1,000 records; use
`--limit 0` to import the whole prepared file. Re-running appends duplicates;
delete the index first if you want to reload it cleanly.

LogHub grants use of its datasets for research or academic work, requires
attribution to [LogHub](https://github.com/logpai/loghub), citation of the
dataset paper where applicable, and inclusion of its license notice with
copies. The downloader and prepared sample copy the notice alongside the data.
Citation: Jieming Zhu, Shilin He, Pinjia He, Jinyang Liu, and Michael R. Lyu,
"Loghub: A Large Collection of System Log Datasets for AI-driven Log
Analytics," ISSRE, 2023. The OpenSSH sample includes IP addresses; review or
anonymize it before sharing.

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