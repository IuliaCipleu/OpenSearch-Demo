# OpenSearch Demo - UCI smart-home data

Local OpenSearch demo built around the UCI Appliances Energy Prediction
dataset. The preparation script keeps the original measurements and derives
location-level temperature, humidity, dew-point, and message fields.

Source: [UCI Appliances Energy Prediction](https://archive.ics.uci.edu/dataset/374/appliances+energy+prediction), DOI
[10.24432/C5VC8G](https://doi.org/10.24432/C5VC8G), CC BY 4.0.

## Indexes

- `uci-appliances-energy`: structured UCI energy and sensor readings.
- `uci-appliances-energy-text`: the same readings with generated `message` text.
- `uci-location-readings`: one document per sensor and timestamp, including
  `location`, `temperature_c`, `humidity_pct`, `dew_point_c`, and `message`.
- `uci-location-readings-semantic`: a small UCI message-search sample.

## Start

Create `.env` with `OPENSEARCH_INITIAL_ADMIN_PASSWORD`, then run PowerShell:

```powershell
docker compose up -d --build
docker compose ps
docker compose logs -f ollama
```

Open Dashboards at <http://localhost:5601> and sign in as `admin`.

## Prepare and import UCI data

```powershell
python scripts\prepare_uci_energy_dataset.py

python scripts\ingest_iot_csv.py `
  --ndjson Dataset\uci_appliances_energy\appliances_energy.ndjson `
  --index uci-appliances-energy --limit 0 --insecure

python scripts\ingest_iot_csv.py `
  --ndjson Dataset\uci_appliances_energy\appliances_energy.ndjson `
  --index uci-appliances-energy-text --limit 0 --insecure

python scripts\ingest_iot_csv.py `
  --ndjson Dataset\uci_appliances_energy\location_readings.ndjson `
  --index uci-location-readings --limit 0 --insecure
```

The importer appends documents. To reload an index, delete it first in Dev
Tools, then rerun the corresponding command:

```http
DELETE /uci-appliances-energy
DELETE /uci-appliances-energy-text
DELETE /uci-location-readings
```

## Optional location-only account

```powershell
python scripts\configure_location_user.py `
  --username kitchen_admin --location kitchen --insecure
```

This creates a read-only account restricted to `location=kitchen` in
`uci-location-readings`.

## Useful UCI queries

Run these in Dashboards Dev Tools.

### Highest temperature and dew-point variation

```http
GET /uci-location-readings/_search
{
  "size": 0,
  "aggs": {
    "max_temperature": { "max": { "field": "temperature_c" } },
    "hottest_location": {
      "terms": {
        "field": "location",
        "size": 1,
        "order": { "temperature_stats.max": "desc" }
      },
      "aggs": {
        "temperature_stats": { "stats": { "field": "temperature_c" } }
      }
    },
    "highest_dew_variation": {
      "terms": {
        "field": "location",
        "size": 1,
        "order": { "dew_stats.std_deviation": "desc" }
      },
      "aggs": {
        "dew_stats": { "extended_stats": { "field": "dew_point_c" } }
      }
    }
  }
}
```

### Search the generated message field

```http
GET /uci-location-readings/_search
{
  "size": 5,
  "query": { "match_phrase": { "message": "Kitchen" } },
  "_source": [
    "@timestamp", "location", "message", "temperature_c",
    "humidity_pct", "dew_point_c"
  ],
  "sort": [{ "@timestamp": "desc" }]
}
```

### Min/max temperature over time

```http
GET /uci-location-readings/_search
{
  "size": 0,
  "query": {
    "bool": {
      "filter": [
        { "exists": { "field": "@timestamp" } },
        { "exists": { "field": "temperature_c" } }
      ]
    }
  },
  "aggs": {
    "temperature_over_time": {
      "date_histogram": {
        "field": "@timestamp",
        "calendar_interval": "day",
        "min_doc_count": 1
      },
      "aggs": {
        "min_temperature": { "min": { "field": "temperature_c" } },
        "max_temperature": { "max": { "field": "temperature_c" } }
      }
    }
  }
}
```

The response contains one timestamped bucket per day. In Dashboards, use the
bucket timestamp as the x-axis and the two metric values as min/max series.

### Find statistically unusual message tokens

```http
GET /uci-location-readings/_search
{
  "size": 0,
  "aggs": {
    "sample": {
      "sampler": { "shard_size": 500 },
      "aggs": {
        "unusual_terms": {
          "significant_text": {
            "field": "message",
            "size": 20,
            "min_doc_count": 3,
            "filter_duplicate_text": true
          }
        }
      }
    }
  }
}
```

The result is statistical significance, not a subjective linguistic judgment;
numeric sensor values can rank above alphabetic words.

## Local Assistant setup

The Compose stack starts Ollama with `qwen3:4b`. Allow OpenSearch to call it:

```http
PUT /_cluster/settings
{
  "persistent": {
    "plugins.ml_commons.connector.private_ip_enabled": true,
    "plugins.ml_commons.trusted_connector_endpoints_regex": [
      "^http://ollama:11434/.*$"
    ]
  }
}
```

Create the connector, then register the returned `connector_id` as a deployed
remote model:

```http
POST /_plugins/_ml/connectors/_create
{
  "name": "Ollama Qwen3 4B",
  "description": "Local Qwen3 model",
  "version": "1.0",
  "protocol": "http",
  "parameters": { "endpoint": "ollama:11434", "model": "qwen3:4b" },
  "credential": { "openAI_key": "local" },
  "client_config": { "read_timeout": 300 },
  "actions": [{
    "action_type": "predict",
    "method": "POST",
    "url": "http://${parameters.endpoint}/v1/chat/completions",
    "headers": {
      "Content-Type": "application/json",
      "Authorization": "Bearer ${credential.openAI_key}"
    },
    "request_body": "{ \"model\": \"${parameters.model}\", \"messages\": [{\"role\":\"developer\",\"content\":\"${parameters.system_prompt:-You are a helpful assistant.}\"},${parameters._chat_history:-}{\"role\":\"user\",\"content\":\"${parameters.prompt}\"}${parameters._interactions:-}], \"reasoning_effort\":\"low\"${parameters.tool_configs:-}}"
  }]
}
```

```http
POST /_plugins/_ml/models/_register?deploy=true
{
  "name": "Ollama Qwen3 4B",
  "function_name": "remote",
  "description": "Local Qwen3 model",
  "connector_id": "<connector_id>"
}
```

The live Assistant uses a read-only `conversational_flow` with UCI search
aggregations, a compact weekly temperature time series, message
`significant_text`, and an `MLModelTool`. Store its root
agent ID in `.plugins-ml-config`:

```powershell
$body = '{"type":"os_chat_root_agent","configuration":{"agent_id":"<root_agent_id>"}}'
$body | docker exec -i opensearch-node1 sh -lc "curl -sk --cert /usr/share/opensearch/config/kirk.pem --key /usr/share/opensearch/config/kirk-key.pem -H 'Content-Type: application/json' -X PUT https://localhost:9200/.plugins-ml-config/_doc/os_chat --data-binary @-"
```

Reload Dashboards and start a new Assistant conversation after changing the
root agent. The Assistant is read-only and scoped to the UCI indexes above.
For a compact chat response, ask for the weekly minimum and maximum
temperature over time. Use the time-series query above when you need daily
points for a line chart in Dashboards.

## Presentation

```powershell
cd presentation
pdflatex presentation.tex
bibtex presentation
pdflatex presentation.tex
pdflatex presentation.tex
```
