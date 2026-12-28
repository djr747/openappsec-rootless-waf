package main

import (
	"encoding/json"
	"net"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"
)

func TestVendorCommandPolicy(t *testing.T) {
	for _, tt := range []struct {
		in   string
		want []string
	}{
		{"/etc/cp/bin/yq eval /etc/cp/conf/local_policy.yaml -o json", []string{"yq-policy-json"}},
		{"/etc/cp/watchdog/cp-nano-watchdog --status --verbose --service cp-nano-http-transaction-handler --id 1", []string{"status", "handler"}},
		{"/etc/cp/watchdog/cp-nano-watchdog --status --verbose --service cp-nano-http-transaction-handler --id 9", nil},
		{"/etc/cp/bin/yq eval /etc/cp/data/secret -o json", nil},
		{"/etc/cp/bin/yq eval /etc/cp/conf/local_policy.yaml -o json; id", nil},
		{"/etc/cp/watchdog/cp-nano-watchdog --status --verbose --service Unknown --id 1", nil},
		{"/bin/sh -c anything", nil},
	} {
		if got := vendorCommand(tt.in); !reflect.DeepEqual(got, tt.want) {
			t.Errorf("vendorCommand(%q) = %v; want %v", tt.in, got, tt.want)
		}
	}
}

func TestConfigureFogEscapesAddressAsJSONString(t *testing.T) {
	address := `http://127.0.0.1:18082/tenant"quoted`
	for _, existingPolicy := range []bool{false, true} {
		name := "new policy"
		if existingPolicy {
			name = "existing policy"
		}
		t.Run(name, func(t *testing.T) {
			policyPath := filepath.Join(t.TempDir(), "policy.json")
			if existingPolicy {
				if err := os.WriteFile(policyPath, []byte(`{"orchestration":{"retained":true}}`), 0600); err != nil {
					t.Fatal(err)
				}
			}
			if err := configureFog(policyPath, address); err != nil {
				t.Fatal(err)
			}
			data, err := os.ReadFile(policyPath)
			if err != nil {
				t.Fatal(err)
			}
			var policy struct {
				Orchestration map[string]json.RawMessage `json:"orchestration"`
			}
			if err := json.Unmarshal(data, &policy); err != nil {
				t.Fatalf("policy is not valid JSON: %v", err)
			}
			var got string
			if err := json.Unmarshal(policy.Orchestration["fog-address"], &got); err != nil {
				t.Fatalf("fog-address is not a JSON string: %v", err)
			}
			if got != address {
				t.Fatalf("fog-address = %q; want %q", got, address)
			}
		})
	}
}

func TestAgentTokenFileIsPassedOnlyAsOrchestrationEnvironment(t *testing.T) {
	path := filepath.Join(t.TempDir(), "agent-token")
	if err := os.WriteFile(path, []byte("one-time-token\n"), 0600); err != nil {
		t.Fatal(err)
	}
	got, err := agentTokenEnvironment(path)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(got, []string{"AGENT_TOKEN=one-time-token"}) {
		t.Fatalf("agentTokenEnvironment() = %#v", got)
	}
}

func TestAgentTokenFileRejectsMissingAndEmptyFiles(t *testing.T) {
	for _, content := range []string{"", " \n	"} {
		path := filepath.Join(t.TempDir(), "agent-token")
		if err := os.WriteFile(path, []byte(content), 0600); err != nil {
			t.Fatal(err)
		}
		if _, err := agentTokenEnvironment(path); err == nil {
			t.Fatalf("agentTokenEnvironment(%q) accepted an empty token", content)
		}
	}
	if _, err := agentTokenEnvironment(filepath.Join(t.TempDir(), "missing")); err == nil {
		t.Fatal("agentTokenEnvironment accepted a missing secret file")
	}
}

func TestWithoutAgentTokenRemovesInheritedSecret(t *testing.T) {
	got := withoutAgentToken([]string{"PATH=/bin", "AGENT_TOKEN=do-not-pass", "OTHER=value"})
	want := []string{"PATH=/bin", "OTHER=value"}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("withoutAgentToken() = %#v; want %#v", got, want)
	}
}

func TestExcludePrometheusSelf(t *testing.T) {
	path := filepath.Join(t.TempDir(), "registered.json")
	input := `{"Registered Services":{"handler":{"Service name":"cp-nano-http-transaction-handler","Service port":12000},"cp-nano-prometheus":{"Service name":"cp-nano-prometheus","Service port":7465}}}`
	if err := os.WriteFile(path, []byte(input), 0600); err != nil {
		t.Fatal(err)
	}
	if err := excludePrometheusSelf(path); err != nil {
		t.Fatal(err)
	}
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var result struct {
		Registered map[string]json.RawMessage `json:"Registered Services"`
	}
	if err := json.Unmarshal(data, &result); err != nil {
		t.Fatal(err)
	}
	if _, ok := result.Registered["cp-nano-prometheus"]; ok {
		t.Fatal("Prometheus self-entry remains in scrape list")
	}
	if _, ok := result.Registered["handler"]; !ok {
		t.Fatal("real handler was removed from scrape list")
	}
}

func TestRemovePrometheusSelf(t *testing.T) {
	path := filepath.Join(t.TempDir(), "registered.json")
	input := `{"Registered Services":{"handler":{"Service name":"cp-nano-http-transaction-handler","Service port":12000},"cp-nano-prometheus":{"Service name":"cp-nano-prometheus","Service port":7465}}}`
	if err := os.WriteFile(path, []byte(input), 0600); err != nil {
		t.Fatal(err)
	}
	if err := removePrometheusSelf(path); err != nil {
		t.Fatal(err)
	}
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var result struct {
		Registered map[string]json.RawMessage `json:"Registered Services"`
	}
	if err := json.Unmarshal(data, &result); err != nil {
		t.Fatal(err)
	}
	if _, ok := result.Registered["cp-nano-prometheus"]; ok {
		t.Fatal("Prometheus self-entry remains in scrape list")
	}
	if _, ok := result.Registered["handler"]; !ok {
		t.Fatal("real handler was removed from scrape list")
	}
	if err := removePrometheusSelf(path); err != nil {
		t.Fatalf("idempotent filter failed: %v", err)
	}
}

func TestCollectPrometheusMapsOnlyDropVerdict(t *testing.T) {
	input := `dropVerdictSum{agent="ci-agent",id="1",process="handler"} 3
` +
		`traffic_inspection_verdict_drop_counter{agent="ci-agent"} 4
` +
		`total_requests_counter{url="/private"} 99
`
	got, err := collectPrometheus(strings.NewReader(input))
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 1 || got["traffic_inspection_verdict_drop_counter"] != (samples{value: 7, count: 2}) {
		t.Fatalf("collectPrometheus() = %#v", got)
	}
}

func TestDropCounterBridgeCountsAttachmentDatagrams(t *testing.T) {
	path := filepath.Join(t.TempDir(), "drop-counter.sock")
	bridge, err := startDropCounterBridge(path)
	if err != nil {
		t.Fatal(err)
	}
	defer bridge.Close()

	client, err := net.DialUnix("unixgram", nil, &net.UnixAddr{Name: path, Net: "unixgram"})
	if err != nil {
		t.Fatal(err)
	}
	defer client.Close()
	for _, payload := range [][]byte{[]byte("DROP\n"), []byte("not-a-verdict"), []byte("DROP\n")} {
		if _, err := client.Write(payload); err != nil {
			t.Fatal(err)
		}
	}

	deadline := time.Now().Add(time.Second)
	for bridge.drops.Load() != 2 && time.Now().Before(deadline) {
		time.Sleep(time.Millisecond)
	}
	if got := bridge.drops.Load(); got != 2 {
		t.Fatalf("drop counter = %d, want exactly 2 valid attachment datagrams", got)
	}
}

func TestMetricsBindRequiresSpecificIP(t *testing.T) {
	for _, tt := range []struct {
		addr string
		ok   bool
	}{
		{"127.0.0.1:9465", true}, {"192.0.2.10:9465", true},
		{"[::1]:9465", true}, {":9465", false}, {"0.0.0.0:9465", false},
		{"[::]:9465", false}, {"dynamichost:9465", false}, {"127.0.0.1:80", false},
	} {
		if got := validMetricsBind(tt.addr); got != tt.ok {
			t.Errorf("validMetricsBind(%q) = %t; want %t", tt.addr, got, tt.ok)
		}
	}
}
