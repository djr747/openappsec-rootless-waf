package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestStatusEndpointExposesOnlyBoundedMetrics(t *testing.T) {
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet || r.URL.Path != "/metrics" {
			t.Fatalf("unexpected upstream request: %s %s", r.Method, r.URL.Path)
		}
		w.Write([]byte("waf_process_running{component=\"nginx\"} 1\nwaf_inspection_prerequisites_ready 1\ntraffic_inspection_verdict_drop_counter 3\ncustomer_metric{client_ip=\"192.0.2.1\"} 9\n"))
	}))
	defer upstream.Close()

	handler := newHandler(upstream.URL + "/metrics")
	req := httptest.NewRequest(http.MethodGet, "/api/status", nil)
	res := httptest.NewRecorder()
	handler.ServeHTTP(res, req)
	if res.Code != http.StatusOK {
		t.Fatalf("status code = %d, want 200: %s", res.Code, res.Body.String())
	}
	body := res.Body.String()
	for _, expected := range []string{`"inspectionReady":true`, `"nginx":true`, `"dropCounter":3`} {
		if !strings.Contains(body, expected) {
			t.Errorf("response missing %s: %s", expected, body)
		}
	}
	if strings.Contains(body, "192.0.2.1") || strings.Contains(body, "customer_metric") {
		t.Fatalf("response leaked unapproved metrics: %s", body)
	}
}

func TestStatusEndpointFailsClosedWhenMetricsUnavailable(t *testing.T) {
	handler := newHandler("http://127.0.0.1:1/metrics")
	req := httptest.NewRequest(http.MethodGet, "/api/status", nil)
	res := httptest.NewRecorder()
	handler.ServeHTTP(res, req)
	if res.Code != http.StatusBadGateway {
		t.Fatalf("status code = %d, want 502", res.Code)
	}
	if strings.Contains(res.Body.String(), "127.0.0.1") {
		t.Fatalf("response exposes upstream address: %s", res.Body.String())
	}
}

func TestReadOnlyRoutesRejectWritesAndUnknownPaths(t *testing.T) {
	handler := newHandler("http://127.0.0.1:9465/metrics")
	for _, tc := range []struct {
		method string
		path   string
		want   int
	}{{http.MethodPost, "/api/status", http.StatusMethodNotAllowed}, {http.MethodGet, "/api/write", http.StatusNotFound}} {
		res := httptest.NewRecorder()
		handler.ServeHTTP(res, httptest.NewRequest(tc.method, tc.path, nil))
		if res.Code != tc.want {
			t.Errorf("%s %s = %d, want %d", tc.method, tc.path, res.Code, tc.want)
		}
	}
}

func TestStatusFetchReturnsUnavailableForClosedUpstream(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(http.ResponseWriter, *http.Request) {}))
	server.Close()
	handler := newHandler(server.URL + "/metrics")
	res := httptest.NewRecorder()
	handler.ServeHTTP(res, httptest.NewRequest(http.MethodGet, "/api/status", nil))
	if res.Code != http.StatusBadGateway {
		t.Fatalf("status code = %d, want 502", res.Code)
	}
}
