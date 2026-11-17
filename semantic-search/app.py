import base64
import json
import os
import ssl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


OPENSEARCH_URL = os.getenv("OPENSEARCH_URL", "https://opensearch-node1:9200").rstrip("/")
INDEX = os.getenv("OPENSEARCH_INDEX", "uci-location-readings-semantic")
MODEL_ID = os.getenv("MODEL_ID", "WV2l26EBCgMrYmcxar8y")
TLS_CONTEXT = ssl._create_unverified_context()


PAGE = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Location readings · Semantic Search</title>
<style>
:root{color-scheme:light;--ink:#17251f;--muted:#68766f;--line:#e0e8e3;--green:#176b4b;--pale:#eef6f1}
*{box-sizing:border-box}body{margin:0;background:#f5f8f6;color:var(--ink);font:16px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
main{width:min(860px,calc(100% - 32px));margin:7vh auto}.eyebrow{text-transform:uppercase;letter-spacing:.12em;font-size:12px;font-weight:700;color:var(--green)}
h1{font-size:clamp(32px,6vw,48px);line-height:1.1;margin:10px 0}p{color:var(--muted)}.panel{background:#fff;border:1px solid var(--line);border-radius:18px;padding:24px;box-shadow:0 10px 28px #1935280a}
form{display:grid;grid-template-columns:1fr 1fr;gap:12px}.wide{grid-column:1/-1}label{display:block;font-size:13px;font-weight:650;margin:0 0 5px}
input{width:100%;border:1px solid #cbd8d0;border-radius:10px;padding:12px 13px;font:inherit;background:white}input:focus{outline:3px solid #176b4b26;border-color:var(--green)}
.searchrow{display:flex;gap:10px}.searchrow input{flex:1}button{border:0;border-radius:10px;background:var(--green);color:white;font:inherit;font-weight:700;padding:0 22px;cursor:pointer}button:disabled{opacity:.65;cursor:wait}
#status{min-height:24px;margin:15px 0;color:var(--muted);font-size:14px}.result{background:#fff;border:1px solid var(--line);border-radius:14px;padding:18px;margin:12px 0}.meta{display:flex;gap:10px;align-items:center;color:var(--muted);font-size:13px}.score{margin-left:auto;background:var(--pale);color:var(--green);border-radius:99px;padding:3px 9px}.message{font-size:17px;margin:9px 0 0;white-space:pre-wrap;overflow-wrap:anywhere}.hint{font-size:13px;margin-top:20px}.hidden{display:none}
@media(max-width:600px){form{grid-template-columns:1fr}.wide{grid-column:auto}.searchrow{flex-direction:column}.searchrow button{padding:12px}}
</style></head><body><main>
<div class="eyebrow">OpenSearch · Semantic search</div><h1>Find readings by meaning</h1>
<p>Describe what you’re looking for in everyday language. Results are limited by your OpenSearch account’s location permissions.</p>
<section class="panel"><form id="form" autocomplete="on">
<div><label for="username">OpenSearch username</label><input id="username" required autocomplete="username" placeholder="kitchen_admin"></div>
<div><label for="password">Password</label><input id="password" type="password" required autocomplete="current-password"></div>
<div class="wide"><label for="query">What are you looking for?</label><div class="searchrow"><input id="query" required placeholder="e.g. a warm and humid kitchen"><button id="submit">Search</button></div></div>
</form><div id="status" role="status" aria-live="polite"></div><div id="results"></div></section>
<p class="hint">Your credentials are sent to OpenSearch for this search and aren’t saved by this page.</p>
</main><script>
const form=document.querySelector('#form'),status=document.querySelector('#status'),results=document.querySelector('#results'),button=document.querySelector('#submit');
form.addEventListener('submit',async e=>{e.preventDefault();results.replaceChildren();status.textContent='Searching…';button.disabled=true;
const username=document.querySelector('#username').value,password=document.querySelector('#password').value,query=document.querySelector('#query').value;
try{const response=await fetch('/api/search',{method:'POST',headers:{'Content-Type':'application/json','Authorization':'Basic '+btoa(unescape(encodeURIComponent(username+':'+password)))},body:JSON.stringify({query})});const data=await response.json();if(!response.ok)throw Error(data.error||'Search failed');const hits=data.hits?.hits||[];status.textContent=hits.length?`Found ${hits.length} matching reading${hits.length===1?'':'s'}.`:'No matching readings found.';
for(const hit of hits){const source=hit._source||{},card=document.createElement('article');card.className='result';const meta=document.createElement('div');meta.className='meta';const date=document.createElement('time');date.textContent=source['@timestamp']?new Date(source['@timestamp']).toLocaleString():'Timestamp unavailable';meta.append(date);const score=document.createElement('span');score.className='score';score.textContent='Match '+Number(hit._score||0).toFixed(2);meta.append(score);const msg=document.createElement('div');msg.className='message';msg.textContent=source.message||'No message text';card.append(meta,msg);results.append(card)}
}catch(err){status.textContent=err.message||'Could not connect to OpenSearch.'}finally{button.disabled=false}});
</script></body></html>'''


class Handler(BaseHTTPRequestHandler):
    def send_json(self, status, value):
        payload = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path not in ("/", "/index.html"):
            self.send_error(404)
            return
        payload = PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        if self.path != "/api/search":
            self.send_json(404, {"error": "Not found"})
            return
        auth = self.headers.get("Authorization", "")
        try:
            scheme, encoded = auth.split(" ", 1)
            if scheme.lower() != "basic":
                raise ValueError()
            credentials = base64.b64decode(encoded).decode("utf-8")
            if ":" not in credentials:
                raise ValueError()
            username, password = credentials.split(":", 1)
            length = min(int(self.headers.get("Content-Length", "0")), 8192)
            body = json.loads(self.rfile.read(length))
            query = str(body.get("query", "")).strip()
            if not username or not password or not query or len(query) > 1000:
                raise ValueError()
        except (ValueError, TypeError, json.JSONDecodeError):
            self.send_json(400, {"error": "Enter valid OpenSearch credentials and a search phrase."})
            return
        request_body = {
            "size": 5,
            "_source": {"excludes": ["message_embedding"]},
            "query": {"neural": {"message_embedding": {
                "query_text": query, "model_id": MODEL_ID, "k": 5
            }}}
        }
        request = Request(
            f"{OPENSEARCH_URL}/{INDEX}/_search",
            data=json.dumps(request_body).encode(),
            headers={"Content-Type": "application/json", "Authorization": "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode()},
            method="POST",
        )
        try:
            with urlopen(request, context=TLS_CONTEXT, timeout=90) as response:
                result = json.loads(response.read())
            self.send_json(200, result)
        except HTTPError as error:
            detail = error.read().decode("utf-8", "replace")
            try:
                parsed = json.loads(detail)
                message = parsed.get("error", {}).get("reason", detail)
                if isinstance(message, dict):
                    message = message.get("reason", detail)
            except (json.JSONDecodeError, AttributeError):
                message = detail
            status = error.code if error.code in (401, 403) else 502
            self.send_json(status, {"error": str(message)[:500]})
        except (URLError, TimeoutError, json.JSONDecodeError) as error:
            self.send_json(502, {"error": f"Could not reach OpenSearch: {error}"})

    def log_message(self, format, *args):
        # Avoid logging request headers or bodies, which may contain credentials.
        super().log_message("%s", args[0] if args else "request")


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
