package main

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"os"
	"strconv"
	"strings"
	"time"
)

const page = `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer"><title>WAF status</title>
<style>
:root{color-scheme:dark;--bg:#0b1020;--panel:#131b2e;--line:#283653;--muted:#9aabc7;--good:#51d6a2;--bad:#ff7c86;--accent:#82aaff}*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at top,#182442,var(--bg) 60%);color:#edf3ff;font:16px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}main{max-width:1050px;margin:auto;padding:42px 22px}.eyebrow{color:var(--accent);font-size:.78rem;letter-spacing:.14em;text-transform:uppercase;font-weight:700}h1{font-size:clamp(2rem,5vw,3.4rem);letter-spacing:-.04em;margin:.3rem 0}.sub{color:var(--muted);margin:0 0 28px}.top{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}.pill{border:1px solid var(--line);background:var(--panel);border-radius:999px;padding:8px 14px;color:var(--muted)}.pill.good{color:var(--good)}.pill.bad{color:var(--bad)}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px}.card{background:linear-gradient(145deg,#17223a,var(--panel));border:1px solid var(--line);border-radius:16px;padding:20px;min-height:145px}.label{color:var(--muted);font-size:.88rem}.value{font-size:1.55rem;font-weight:700;margin-top:18px}.dot{display:inline-block;width:9px;height:9px;border-radius:50%;background:var(--bad);margin-right:9px}.dot.on{background:var(--good);box-shadow:0 0 14px #51d6a277}.footer{color:var(--muted);font-size:.83rem;margin-top:24px}.refresh{border:1px solid var(--line);border-radius:8px;background:#182442;color:#edf3ff;padding:8px 12px;cursor:pointer}.refresh:hover{border-color:var(--accent)}
</style></head><body><main><div class="top"><div><div class="eyebrow">Open-AppSec · Operations</div><h1>WAF status</h1><p class="sub">Read-only view of runtime health and verified enforcement signals.</p></div><div><span id="state" class="pill">Loading status…</span> <button class="refresh" id="refresh">Refresh</button></div></div>
<section class="grid" aria-live="polite"><article class="card"><div class="label">Inspection prerequisites</div><div class="value" id="inspection">Unknown</div></article><article class="card"><div class="label">NGINX process</div><div class="value" id="nginx">Unknown</div></article><article class="card"><div class="label">Transaction handler</div><div class="value" id="handler">Unknown</div></article><article class="card"><div class="label">Prevent verdicts</div><div class="value" id="drops">Unavailable</div></article></section>
<p class="footer">Status is read-only. A healthy process is not proof that inspection is active. Prevent verdicts are shown only when the native exporter provides them. Refreshes every 15 seconds.</p></main>
<script>
const el=id=>document.getElementById(id);function show(id,on){el(id).innerHTML='<span class="dot '+(on?'on':'')+'"></span>'+(on?'Running':'Not running')}
async function refresh(){try{const r=await fetch('/api/status',{cache:'no-store',headers:{Accept:'application/json'}});if(!r.ok)throw new Error('status unavailable');const d=await r.json();el('state').textContent=d.inspectionReady?'Inspection prerequisites ready':'Inspection not ready';el('state').className='pill '+(d.inspectionReady?'good':'bad');el('inspection').innerHTML='<span class="dot '+(d.inspectionReady?'on':'')+'"></span>'+(d.inspectionReady?'Ready':'Not ready');show('nginx',!!d.components.nginx);show('handler',!!d.components.handler);el('drops').textContent=d.dropCounter===null?'Unavailable':String(d.dropCounter)}catch(_){el('state').textContent='Status unavailable';el('state').className='pill bad';el('inspection').textContent='Unavailable';el('nginx').textContent='Unavailable';el('handler').textContent='Unavailable';el('drops').textContent='Unavailable'}}
el('refresh').addEventListener('click',refresh);refresh();setInterval(refresh,15000);
</script></body></html>`

type status struct {
	InspectionReady bool            `json:"inspectionReady"`
	Components      map[string]bool `json:"components"`
	DropCounter     *float64        `json:"dropCounter"`
}

var componentNames = map[string]bool{
	"orchestration": true, "registrator": true, "cache": true,
	"handler": true, "exporter": true, "nginx": true,
}

func newHandler(metricsURL string) http.Handler {
	parsed, err := url.Parse(metricsURL)
	if err != nil || parsed.Scheme != "http" || parsed.Host == "" || parsed.User != nil || parsed.RawQuery != "" || parsed.Fragment != "" || parsed.Path != "/metrics" {
		panic("WAF_METRICS_URL must be an HTTP URL ending in /metrics")
	}
	client := &http.Client{Timeout: 3 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	mux := http.NewServeMux()
	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/" || r.Method != http.MethodGet {
			http.NotFound(w, r)
			return
		}
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		w.Header().Set("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("Cache-Control", "no-store")
		_, _ = w.Write([]byte(page))
	})
	mux.HandleFunc("/api/status", func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet {
			w.Header().Set("Allow", http.MethodGet)
			http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
			return
		}
		if r.URL.RawQuery != "" {
			http.NotFound(w, r)
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 3*time.Second)
		defer cancel()
		req, _ := http.NewRequestWithContext(ctx, http.MethodGet, metricsURL, nil)
		resp, err := client.Do(req)
		if err != nil {
			http.Error(w, "WAF metrics unavailable", http.StatusBadGateway)
			return
		}
		defer resp.Body.Close()
		if resp.StatusCode != http.StatusOK {
			http.Error(w, "WAF metrics unavailable", http.StatusBadGateway)
			return
		}
		result, err := parseMetrics(resp.Body)
		if err != nil {
			http.Error(w, "WAF metrics invalid", http.StatusBadGateway)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "no-store")
		_ = json.NewEncoder(w).Encode(result)
	})
	return mux
}

func parseMetrics(reader interface{ Read([]byte) (int, error) }) (status, error) {
	result := status{Components: map[string]bool{}}
	scanner := bufio.NewScanner(reader)
	scanner.Buffer(make([]byte, 4096), 1<<20)
	for scanner.Scan() {
		line := scanner.Text()
		if strings.HasPrefix(line, "waf_process_running{") {
			start := strings.Index(line, `component="`)
			if start < 0 {
				continue
			}
			start += len(`component="`)
			end := strings.IndexByte(line[start:], '"')
			if end < 0 {
				return status{}, fmt.Errorf("invalid component metric")
			}
			name := line[start : start+end]
			if !componentNames[name] {
				continue
			}
			value := strings.Fields(line[strings.LastIndex(line, "}")+1:])
			if len(value) != 1 || (value[0] != "0" && value[0] != "1") {
				return status{}, fmt.Errorf("invalid component value")
			}
			result.Components[name] = value[0] == "1"
			continue
		}
		if strings.HasPrefix(line, "waf_inspection_prerequisites_ready ") {
			value := strings.TrimSpace(strings.TrimPrefix(line, "waf_inspection_prerequisites_ready "))
			if value != "0" && value != "1" {
				return status{}, fmt.Errorf("invalid inspection readiness")
			}
			result.InspectionReady = value == "1"
			continue
		}
		if strings.HasPrefix(line, "traffic_inspection_verdict_drop_counter ") {
			value := strings.TrimSpace(strings.TrimPrefix(line, "traffic_inspection_verdict_drop_counter "))
			n, err := strconv.ParseFloat(value, 64)
			if err != nil || n < 0 {
				return status{}, fmt.Errorf("invalid drop counter")
			}
			result.DropCounter = &n
		}
	}
	if err := scanner.Err(); err != nil {
		return status{}, err
	}
	if len(result.Components) == 0 {
		return status{}, fmt.Errorf("missing WAF process metrics")
	}
	return result, nil
}

func main() {
	bind := os.Getenv("STATUS_UI_BIND")
	if bind == "" {
		bind = ":8081"
	}
	metricsURL := os.Getenv("WAF_METRICS_URL")
	if metricsURL == "" {
		metricsURL = "http://waf:9465/metrics"
	}
	server := &http.Server{Addr: bind, Handler: newHandler(metricsURL), ReadHeaderTimeout: 3 * time.Second, WriteTimeout: 5 * time.Second, IdleTimeout: 15 * time.Second}
	if err := server.ListenAndServe(); err != nil && err != http.ErrServerClosed {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
