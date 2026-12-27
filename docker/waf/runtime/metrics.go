package main

import (
	"bufio"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"strconv"
	"strings"
	"sync"
	"time"
)

const exportLimit = 1 << 20

var permittedMetrics = map[string]string{
	"dropVerdictSum":                          "traffic_inspection_verdict_drop_counter",
	"drop_verdict_counter":                    "traffic_inspection_verdict_drop_counter",
	"traffic_inspection_verdict_drop_counter": "traffic_inspection_verdict_drop_counter",
}

type samples struct {
	value float64
	count int
}

func collectPrometheus(input io.Reader) (map[string]samples, error) {
	result := map[string]samples{}
	limited := &io.LimitedReader{R: input, N: exportLimit + 1}
	scanner := bufio.NewScanner(limited)
	for scanner.Scan() {
		line := scanner.Text()
		end := strings.IndexAny(line, "{ 	")
		if end < 1 {
			continue
		}
		sourceName := line[:end]
		name, permitted := permittedMetrics[sourceName]
		if !permitted {
			continue
		}
		if line[end] == '{' {
			end = strings.LastIndexByte(line, '}') + 1
			if end < len(sourceName)+2 {
				return nil, fmt.Errorf("malformed exporter labels")
			}
		}
		fields := strings.Fields(line[end:])
		if len(fields) != 1 {
			return nil, fmt.Errorf("unexpected sample shape")
		}
		value, err := strconv.ParseFloat(fields[0], 64)
		if err != nil {
			return nil, fmt.Errorf("invalid metric sample")
		}
		sum := result[name]
		sum.value += value
		sum.count++
		result[name] = sum
	}
	if err := scanner.Err(); err != nil {
		return nil, err
	}
	if limited.N <= 0 {
		return nil, fmt.Errorf("exporter payload too large")
	}
	return result, nil
}

type managementServer struct {
	*http.Server
	listener net.Listener
}

func (s *managementServer) run() error { return s.Serve(s.listener) }

func metricsServer(bind string, bridge *dropCounterBridge) (*managementServer, error) {
	if !validMetricsBind(bind) {
		return nil, fmt.Errorf("metrics must bind a specific address on an unprivileged port")
	}
	listener, err := net.Listen("tcp", bind)
	if err != nil {
		return nil, err
	}
	client := &http.Client{
		Timeout:       5 * time.Second,
		Transport:     &http.Transport{DisableKeepAlives: true},
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
	var scrape sync.Mutex
	server := &http.Server{
		ReadHeaderTimeout: 3 * time.Second, WriteTimeout: 8 * time.Second, IdleTimeout: 15 * time.Second,
		Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.URL.Path != "/metrics" || r.URL.RawQuery != "" {
				http.NotFound(w, r)
				return
			}
			if r.Method != http.MethodGet {
				w.Header().Set("Allow", "GET")
				w.WriteHeader(http.StatusMethodNotAllowed)
				return
			}
			if !scrape.TryLock() {
				http.Error(w, "scrape in progress", http.StatusServiceUnavailable)
				return
			}
			defer scrape.Unlock()
			if err := removePrometheusSelf("/etc/cp/conf/orchestrations_registered_services.json"); err != nil {
				http.Error(w, "native exporter registry unavailable", http.StatusServiceUnavailable)
				return
			}
			resp, err := client.Get("http://127.0.0.1:7465/metrics")
			if err != nil {
				http.Error(w, "native exporter unavailable", http.StatusBadGateway)
				return
			}
			defer resp.Body.Close()
			if resp.StatusCode != http.StatusOK {
				http.Error(w, "native exporter unavailable", http.StatusBadGateway)
				return
			}
			series, err := collectPrometheus(resp.Body)
			if err != nil {
				http.Error(w, "native exporter returned invalid data", http.StatusBadGateway)
				return
			}
			w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
			fmt.Fprintln(w, "# TYPE waf_process_running gauge")
			for _, svc := range services {
				fmt.Fprintf(w, "waf_process_running{component=%q} %d\n", svc.name, boolGauge(processRunning(svc)))
			}
			_, policy := os.Stat("/etc/cp/conf/waap/waap.policy")
			_, socket := os.Stat("/dev/shm/check-point/cp-nano-http-transaction-handler-1")
			fmt.Fprintln(w, "# TYPE waf_inspection_prerequisites_ready gauge")
			fmt.Fprintf(w, "waf_inspection_prerequisites_ready %d\n", boolGauge(policy == nil && socket == nil && processRunning(services[3])))
			for name, sample := range series {
				if name == "traffic_inspection_verdict_drop_counter" {
					continue
				}
				if strings.HasSuffix(name, "_average") {
					sample.value /= float64(sample.count)
				}
				fmt.Fprintf(w, "%s %g\n", name, sample.value)
			}
			dropSamples := series["traffic_inspection_verdict_drop_counter"]
			fmt.Fprintln(w, "# TYPE traffic_inspection_verdict_drop_counter counter")
			fmt.Fprintf(w, "traffic_inspection_verdict_drop_counter %g", dropSamples.value+float64(bridge.drops.Load()))
			fmt.Fprintln(w)
		}),
	}
	return &managementServer{server, listener}, nil
}

func boolGauge(value bool) int {
	if value {
		return 1
	}
	return 0
}
