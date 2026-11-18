# OpenSearch-Demo

A local OpenSearch demo centered on a public, timestamped smart-home energy
dataset, with an earlier mixed-source experiment documented below.

## Seminar presentation

The Beamer source is `presentation.tex`, with its cited sources in
`references.bib`. Compile with a LaTeX distribution that includes Beamer,
TikZ, `natbib`, and BibTeX by running `pdflatex presentation.tex`,
`bibtex presentation`, then `pdflatex presentation.tex` twice. The slides
introduce OpenSearch's architecture, applications, advantages, and trade-offs,
then use the current UCI smart-home demo as a case study. They distinguish
source measurements, generated message text, and derived measures.

## Current demo dataset: UCI Appliances Energy Prediction

The current dashboard dataset is a single public smart-home time series from
the [UCI Machine Learning Repository](https://archive.ics.uci.edu/dataset/374/appliances+energy+prediction).
It contains 19,735 records collected at ten-minute intervals, including
appliance and lighting energy use and indoor/outdoor sensor measurements. The
source reports no missing values. The preparation script downloads the official
UCI archive, retains the original CSV, and writes timestamped OpenSearch NDJSON:

```powershell
python scripts\prepare_uci_energy_dataset.py
python scripts\ingest_iot_csv.py --ndjson Dataset\uci_appliances_energy\appliances_energy.ndjson --index uci-appliances-energy-text --limit 0 --insecure
```

This imports all records into a new `uci-appliances-energy-text` index; it does
not delete or alter the existing `uci-appliances-energy` index. Each document's
`message` is varied, synthetic text generated from that record's actual energy
and sensor readings. `synthetic_text: true` identifies it as generated; the
original measurements and `event.original` are preserved. The text is
descriptive only and does not infer events or abnormal conditions.

In Dashboards, create a data view for the exact index
`uci-appliances-energy-text` and select `@timestamp`. For text search, try
`message: "kitchen"` or `message: "humidity"` in Discover, then add `message`
and `energy.appliances_wh` as columns. For a useful trend visualization, make a
date histogram and plot the average of `energy.appliances_wh` rather than
document count.

### Location categories and restricted users

The preparation script also writes one location-only document per sensor and
timestamp. Each has a keyword `location` for access control, a `category`
(`indoor` or `outdoor`) for plots, and only that sensor's source temperature
and humidity readings. It also derives dew point and absolute humidity from
those two readings and adds clearly defined temperature and humidity bands.
The bands are demo bins, not comfort or health classifications. Import this
separate index:

```powershell
python scripts\ingest_iot_csv.py --ndjson Dataset\uci_appliances_energy\location_readings.ndjson --index uci-location-readings --limit 0 --insecure
```

Create the kitchen-only account. The script prompts for a new password without
printing or storing it; the OpenSearch admin password is read from `.env`:

```powershell
python scripts\configure_location_user.py --username kitchen_admin --location kitchen --insecure
```

`kitchen_admin` gets read-only document-level security for
`location=kitchen` in `uci-location-readings`, plus the Dashboards user role.
It can read saved objects in the shared Global tenant and create its own
Dashboards objects in the `kitchen_workspace` tenant. Despite its username,
this account is not an administrator. The existing `admin` account retains its
full access. Do not grant the restricted account access to
`uci-appliances-energy-text`: those household-wide documents contain readings
for every location.

The restricted user cannot create OpenSearch indices; `uci-location-readings`
already exists. In Dashboards, switch to **Global** as `admin` and save/copy the
sample dashboard there so `kitchen_admin` can view it. To create a data view or
dashboard of their own, `kitchen_admin` switches to **kitchen_workspace** and
creates a data view for `uci-location-readings` with `@timestamp`.
Visualizations can group by `location`, `category`, `temperature_band`, or
`humidity_band`, and chart `temperature_c`, `humidity_pct`, `dew_point_c`, or
`absolute_humidity_g_m3`.

### Semantic search app

The searchable app runs beside OpenSearch and sends each phrase to the deployed
embedding model. First create `uci-location-readings-semantic`, map
`message_embedding` as a 384-dimensional `knn_vector`, and reindex readings
through the `location-message-embedding` pipeline as described in the semantic
search walkthrough. Then grant a location reader access to the semantic index
using the admin account from `.env`:

```powershell
python scripts\grant_semantic_location_access.py --location kitchen --insecure
docker compose up -d --build semantic-search
```

Open <http://localhost:8080>, sign in with the existing OpenSearch user (for
example, `kitchen_admin`), and search in plain language. The app forwards that
user's credentials to OpenSearch for the request; it does not store them. The
role grant is read-only and applies the same `location=kitchen` document-level
security filter to `uci-location-readings-semantic`, so the existing account
works after this grant without receiving access to other locations. Run the
grant command once for each location account you want to enable. Change the
`SEMANTIC_MODEL_ID` value if OpenSearch assigned a different deployed model
ID. By default, Compose connects the app to the local OpenSearch service in this
repository. To connect it to the cluster you used in Dev Tools, set
`SEMANTIC_OPENSEARCH_URL` to that cluster's endpoint and set
`SEMANTIC_OPENSEARCH_INDEX` and `SEMANTIC_MODEL_ID` to its index and deployed
model ID in `.env`, then rebuild the app. The app container must be able to
reach that endpoint over the network.

The source provides timestamps but does not specify their timezone. OpenSearch
interprets timezone-naive timestamps as UTC, so treat this as the dataset's
recorded timeline, not a verified UTC timeline. Dataset attribution and license
are saved beside the downloaded data in
`Dataset/uci_appliances_energy/ATTRIBUTION.txt`. Cite: Luis Candanedo, “Data
driven prediction models of energy use of appliances in a low-energy house,”
UCI Machine Learning Repository, DOI: [10.24432/C5VC8G](https://doi.org/10.24432/C5VC8G).
The dataset is licensed under CC BY 4.0.

## Prepare samples from the local data and free-text logs

The following section documents the earlier mixed-source experiment; it is
separate from the current UCI time-series dashboard dataset.

The local datasets contain IoT, Linux, network, and Windows data in different
formats. A small LogHub OpenSSH sample adds authentication messages for
full-text searching. Download it and its license notice, then prepare all
available samples (the preparation script skips unavailable original source
files and keeps any already-prepared samples):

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

To make the prepared sources searchable together, load them into one shared
`security-events` index:

```powershell
python scripts\ingest_iot_csv.py --all-samples --insecure
```

The loader uses the sample manifest to find each source file, and imports
documents with shared fields such as `message`, `event.original`, and
`source.family`. The default is up to 1,000 records **per source file**; use
`--limit 0` to import every prepared record.

In Dashboards **Discover**, create a data view for `security-events` and search
across the whole collection or filter by source, for example:

```text
message:"Failed password"
source.family:"openssh"
source.family:"network" AND message:"http"
```

This unifies search and filtering, not the underlying events: the datasets have
no verified shared incident ID or common timeline, so a hit from one source
does not imply that a hit from another source is related. Only documents with
`@timestamp` can participate in time-based charts; the original Windows and
OpenSSH timestamps are retained as local/source text because their timezone or
year is not established.

For SSH-only exploration, import one prepared file into its own index with
`python scripts\ingest_iot_csv.py --ndjson Dataset\demo_sample\openssh.ndjson --insecure`.
Re-running either import appends documents; delete the target index before
reloading it to avoid duplicates.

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
docker compose up -d --build
docker compose ps
```

Wait until both OpenSearch nodes and Dashboards show as running before continuing.
The importer also checks cluster health and waits up to 90 seconds for OpenSearch
to become ready; if it is still starting after that, check
`docker compose logs opensearch-node1 opensearch-node2`.

### Local generative model

The Compose setup also starts Ollama and pulls the local `qwen3:4b` chat model
into the persistent `ollama-data` volume. The first startup downloads roughly
2.5 GB and can take several minutes. The service is available to the other
containers at `http://ollama:11434`.

To watch the initial model download, use `docker compose logs -f ollama`.
The Compose file requests all available Docker GPU resources; if Docker
Desktop is not configured for GPU passthrough, remove the `gpus: all` line and
the model will run on CPU instead.

The default model can be changed before startup by adding, for example,
`OLLAMA_MODEL=qwen3:8b` to `.env`. The connector request below must use the
same model name.

The Dashboards image enables the OpenSearch Assistant UI, and the OpenSearch
nodes enable the ML Commons agent and RAG features. To connect the Assistant to
Qwen3, open **Dev Tools** as `admin` after the services are ready and run the
following requests. Keep the returned connector ID and model ID for the
Assistant setup.

```http
PUT _cluster/settings
{
  "persistent": {
    "plugins.ml_commons.connector.private_ip_enabled": true,
    "plugins.ml_commons.trusted_connector_endpoints_regex": [
      "^http://ollama:11434/.*$"
    ]
  }
}
```

```http
POST _plugins/_ml/connectors/_create
{
  "name": "Ollama Qwen3 4B",
  "description": "Local Qwen3 chat model for the OpenSearch Assistant",
  "version": "1.0",
  "protocol": "http",
  "parameters": {
    "endpoint": "ollama:11434",
    "model": "qwen3:4b"
  },
  "credential": {
    "openAI_key": "local"
  },
  "client_config": {
    "read_timeout": 300
  },
  "actions": [
    {
      "action_type": "predict",
      "method": "POST",
      "url": "http://${parameters.endpoint}/v1/chat/completions",
      "headers": {
        "Content-Type": "application/json",
        "Authorization": "Bearer ${credential.openAI_key}"
      },
      "request_body": "{ \"model\": \"${parameters.model}\", \"messages\": [{\"role\":\"developer\",\"content\":\"${parameters.system_prompt:-You are a helpful assistant.}\"},${parameters._chat_history:-}{\"role\":\"user\",\"content\":\"${parameters.prompt}\"}${parameters._interactions:-}], \"reasoning_effort\":\"low\"${parameters.tool_configs:-}}"
    }
  ]
}
```

Register the model using the `connector_id` returned by the previous request:

```http
POST _plugins/_ml/models/_register?deploy=true
{
  "name": "Ollama Qwen3 4B",
  "function_name": "remote",
  "description": "Local Qwen3 chat model",
  "connector_id": "<connector_id>"
}
```

The existing `all-MiniLM-L6-v2` model remains the embedding model for semantic
search. Qwen3 is the separate generative model for natural-language answers
and PPL generation.

#### Finish the Assistant root-agent configuration

The Assistant panel also needs a root agent; it cannot use a model connector
by itself. The demo uses a `conversational_flow` agent with `app_type: os_chat`
and conversation memory, wrapped by a small root `flow` agent. The inner flow
first gathers index metadata and then asks Qwen3 to summarize it. Save the
wrapper agent ID in the protected ML configuration index. The demo super-admin
certificate is available inside the OpenSearch container:

```powershell
$body = '{"type":"os_chat_root_agent","configuration":{"agent_id":"<root_agent_id>"}}'
$body | docker exec -i opensearch-node1 sh -lc "curl -sk --cert /usr/share/opensearch/config/kirk.pem --key /usr/share/opensearch/config/kirk-key.pem -H 'Content-Type: application/json' -X PUT https://localhost:9200/.plugins-ml-config/_doc/os_chat --data-binary @-"
```

Reload Dashboards after this write. This `os_chat` document is the setting
that tells the UI which root agent to invoke; without it, the panel displays
“Failed to find config with the provided config id: os_chat”.

The inventory-first flow keeps the live demo reliable with local Qwen3: some
Qwen3/Ollama tool-call responses encode the tool-call index as `0.0`, while the
OpenSearch follow-up parser expects an integer.

## Legacy: load the original fridge-only sample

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
