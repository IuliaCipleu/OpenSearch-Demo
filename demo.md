# OpenSearch Dashboards Dev Tools cheat sheet.
# This is a request script, not a single JSON document.
# Run one request at a time.

# 1. Cluster health
GET /_cluster/health?pretty

# 2. Nodes
GET /_cat/nodes?v&h=name,ip,node.role,heap.percent,ram.percent,cpu,load_1m

# 3. Shards for the UCI location index
GET /_cat/shards/uci-location-readings?v&h=index,shard,prirep,state,docs,store,node

# 4. Inspect the mapping
GET /uci-location-readings/_mapping?pretty

# 5. Return complete sample records
GET /uci-location-readings/_search
{
  "size": 3,
  "track_total_hits": true,
  "query": {
    "match_all": {}
  },
  "_source": true,
  "sort": [
    {
      "@timestamp": "asc"
    }
  ]
}

# 6. Search generated sensor messages
GET /uci-location-readings/_search
{
  "size": 5,
  "query": {
    "match_phrase": {
      "message": "Kitchen"
    }
  },
  "_source": [
    "@timestamp",
    "location",
    "location_label",
    "category",
    "message",
    "temperature_c",
    "humidity_pct",
    "dew_point_c",
    "absolute_humidity_g_m3"
  ],
  "sort": [
    {
      "@timestamp": "desc"
    }
  ]
}

# 7. Filter hot and humid readings
GET /uci-location-readings/_search
{
  "size": 10,
  "query": {
    "bool": {
      "filter": [
        {
          "range": {
            "temperature_c": {
              "gte": 25
            }
          }
        },
        {
          "range": {
            "humidity_pct": {
              "gte": 60
            }
          }
        }
      ]
    }
  },
  "_source": [
    "@timestamp",
    "location",
    "temperature_c",
    "humidity_pct",
    "dew_point_c",
    "message"
  ],
  "sort": [
    {
      "temperature_c": "desc"
    }
  ]
}

# 8. Highest temperature and hottest location
GET /uci-location-readings/_search
{
  "size": 0,
  "aggs": {
    "maximum_temperature": {
      "max": {
        "field": "temperature_c"
      }
    },
    "hottest_location": {
      "terms": {
        "field": "location",
        "size": 1,
        "order": {
          "max_temperature": "desc"
        }
      },
      "aggs": {
        "max_temperature": {
          "max": {
            "field": "temperature_c"
          }
        },
        "avg_humidity": {
          "avg": {
            "field": "humidity_pct"
          }
        },
        "avg_dew_point": {
          "avg": {
            "field": "dew_point_c"
          }
        }
      }
    }
  }
}

# 9. Daily temperature, humidity, dew point, and comfort score
# Lower comfort_score means closer to 22 C and 45% relative humidity.
GET /uci-location-readings/_search
{
  "size": 0,
  "query": {
    "bool": {
      "filter": [
        {
          "exists": {
            "field": "@timestamp"
          }
        },
        {
          "exists": {
            "field": "temperature_c"
          }
        },
        {
          "exists": {
            "field": "humidity_pct"
          }
        },
        {
          "exists": {
            "field": "dew_point_c"
          }
        }
      ]
    }
  },
  "aggs": {
    "environment_over_time": {
      "date_histogram": {
        "field": "@timestamp",
        "calendar_interval": "day",
        "min_doc_count": 1
      },
      "aggs": {
        "min_temperature": {
          "min": {
            "field": "temperature_c"
          }
        },
        "max_temperature": {
          "max": {
            "field": "temperature_c"
          }
        },
        "avg_temperature": {
          "avg": {
            "field": "temperature_c"
          }
        },
        "min_humidity": {
          "min": {
            "field": "humidity_pct"
          }
        },
        "max_humidity": {
          "max": {
            "field": "humidity_pct"
          }
        },
        "avg_humidity": {
          "avg": {
            "field": "humidity_pct"
          }
        },
        "min_dew_point": {
          "min": {
            "field": "dew_point_c"
          }
        },
        "max_dew_point": {
          "max": {
            "field": "dew_point_c"
          }
        },
        "avg_dew_point": {
          "avg": {
            "field": "dew_point_c"
          }
        },
        "comfort_score": {
          "bucket_script": {
            "buckets_path": {
              "temperature": "avg_temperature",
              "humidity": "avg_humidity"
            },
            "script": "Math.sqrt(Math.pow((params.temperature - 22.0) / 5.0, 2) + Math.pow((params.humidity - 45.0) / 20.0, 2))"
          }
        }
      }
    }
  }
}

# 10. Find statistically unusual message terms
GET /uci-location-readings/_search
{
  "size": 0,
  "aggs": {
    "sample": {
      "sampler": {
        "shard_size": 500
      },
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
