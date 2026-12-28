// waf-runtime is a small PID 1 for the real open-appsec processes. It is not a shell.
// It runs as a non-privileged user (UID 65532) and starts the real open-appsec
// binaries. Their executables and shared libraries are installed during the
// image build.
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io/fs"
	"log"
	"net/netip"
	"net/url"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
)

const (
	confDir = "/etc/cp/conf"
	runDir  = "/tmp/waf-run"
	startup = "--service_startup=true"
)

type service struct {
	name   string
	path   string
	args   []string
	vendor bool
}

var services = []service{
	{"orchestration", "/etc/cp/orchestration/cp-nano-orchestration", []string{"--orchestration-mode=hybrid_mode"}, true},
	{"registrator", "/etc/cp/attachmentRegistrator/cp-nano-attachment-registrator", nil, true},
	{"cache", "/etc/cp/agentCache/cp-nano-agent-cache", nil, true},
	{"handler", "/etc/cp/HttpTransactionHandler/cp-nano-http-transaction-handler", []string{"--id=1"}, true},
	{"exporter", "/etc/cp/prometheus/cp-nano-prometheus", nil, true},
	{"nginx", "/usr/sbin/nginx", []string{"-g", "daemon off;"}, false},
}

func vendorCommand(cmd string) []string {
	switch cmd {
	case "/etc/cp/bin/yq eval /etc/cp/conf/local_policy.yaml -o json":
		return []string{"yq-policy-json"}
	case "nginx -t 2>&1; echo $?":
		return []string{"nginx-test"}
	case "nginx -s reload 2>&1;":
		return []string{"nginx-reload"}
	case "hostname", "arch", "uname -r", `openssl version -d | cut -d" " -f2 | cut -d"\"" -f2`:
		return []string{cmd}
	}
	const prefix = "/etc/cp/watchdog/cp-nano-watchdog --status --verbose --service "
	if !strings.HasPrefix(cmd, prefix) {
		return nil
	}
	name := strings.TrimPrefix(cmd, prefix)
	for _, svc := range services {
		base := filepath.Base(svc.path)
		if svc.name == "handler" {
			base += " --id 1"
		}
		if name == base {
			return []string{"status", svc.name}
		}
	}
	return nil
}

func processRunning(svc service) bool {
	data, err := os.ReadFile(filepath.Join(runDir, svc.name+".pid"))
	if err != nil {
		return false
	}
	pid, err := strconv.Atoi(string(data))
	if err != nil || pid <= 1 {
		return false
	}
	path, err := os.Readlink(fmt.Sprintf("/proc/%d/exe", pid))
	return err == nil && path == svc.path
}

func nativeCommand(raw string) error {
	parts := vendorCommand(raw)
	if len(parts) == 0 {
		return fmt.Errorf("vendor command is not supported by the native launcher: %q", raw)
	}
	switch parts[0] {
	case "yq-policy-json":
		ctx, stop := context.WithTimeout(context.Background(), 20*time.Second)
		defer stop()
		cmd := exec.CommandContext(ctx, "/etc/cp/bin/yq", "eval", "/etc/cp/conf/local_policy.yaml", "-o", "json")
		cmd.Stdout, cmd.Stderr = os.Stdout, os.Stderr
		return cmd.Run()
	case "nginx-test":
		testNginxForVendor()
	case "nginx-reload":
		return reloadNginx()
	case "status":
		for _, svc := range services {
			if svc.name == parts[1] && processRunning(svc) {
				fmt.Println("registered, running")
				return nil
			}
		}
		fmt.Println("not-registered, not-running")
	case "hostname":
		name, err := os.Hostname()
		if err != nil {
			return err
		}
		fmt.Println(name)
	case "arch", "uname -r":
		var u syscall.Utsname
		if err := syscall.Uname(&u); err != nil {
			return err
		}
		field := u.Machine[:]
		if parts[0] == "uname -r" {
			field = u.Release[:]
		}
		for _, c := range field {
			if c == 0 {
				break
			}
			fmt.Printf("%c", c)
		}
		fmt.Println()
	case `openssl version -d | cut -d" " -f2 | cut -d"\"" -f2`:
		if _, err := os.Stat("/etc/ssl/certs"); err != nil {
			return err
		}
		fmt.Println("/etc/ssl")
	default:
		return fmt.Errorf("native launcher command is not implemented: %q", parts[0])
	}
	return nil
}

func seedConfig() error {
	for _, dir := range []string{confDir, "/var/log/nano_agent/trace_export_files", "/var/log/nano_agent/event_buffer", "/dev/shm/check-point", "/dev/shm/static_resources", runDir} {
		if err := os.MkdirAll(dir, 0750); err != nil {
			return err
		}
	}
	if _, err := os.Stat("/opt/waf/seed"); err != nil {
		return nil
	}
	seed := os.DirFS("/opt/waf/seed")
	return fs.WalkDir(seed, ".", func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if path == "." {
			return nil
		}
		dst := filepath.Join(confDir, path)
		if d.IsDir() {
			return os.MkdirAll(dst, 0750)
		}
		if !d.Type().IsRegular() {
			return fmt.Errorf("unexpected seed file type: %s", path)
		}
		if _, err := os.Stat(dst); err == nil {
			return nil
		} else if !os.IsNotExist(err) {
			return err
		}
		contents, err := fs.ReadFile(seed, path)
		if err != nil {
			return err
		}
		return os.WriteFile(dst, contents, 0600)
	})
}

func configureFog(policyPath, address string) error {
	if address == "" {
		return nil
	}
	u, err := url.Parse(address)
	if err != nil || u.Host == "" || u.Port() == "" {
		return fmt.Errorf("FOG_ADDRESS must be a URL with host and port, e.g. http://127.0.0.1:18082")
	}
	encodedAddress, err := json.Marshal(address)
	if err != nil {
		return err
	}
	data, err := os.ReadFile(policyPath)
	if err != nil {
		if !os.IsNotExist(err) {
			return err
		}
		data = []byte(`{"orchestration":{"fog-address":` + string(encodedAddress) + `}}`)
	} else {
		var policy map[string]json.RawMessage
		if err := json.Unmarshal(data, &policy); err != nil {
			return err
		}
		var orchestration map[string]json.RawMessage
		if raw, ok := policy["orchestration"]; ok && len(raw) > 0 {
			if err := json.Unmarshal(raw, &orchestration); err != nil {
				return fmt.Errorf("invalid orchestration policy: %w", err)
			}
		}
		if orchestration == nil {
			orchestration = map[string]json.RawMessage{}
		}
		orchestration["fog-address"] = json.RawMessage(encodedAddress)
		policy["orchestration"], err = json.Marshal(orchestration)
		if err != nil {
			return err
		}
		data, err = json.Marshal(policy)
		if err != nil {
			return err
		}
	}
	temporary, err := os.CreateTemp(filepath.Dir(policyPath), ".fog-policy-")
	if err != nil {
		return err
	}
	defer os.Remove(temporary.Name())
	_, writeErr := temporary.Write(data)
	closeErr := temporary.Close()
	if writeErr != nil {
		return writeErr
	}
	if closeErr != nil {
		return closeErr
	}
	return os.Rename(temporary.Name(), policyPath)
}

func agentTokenEnvironment(path string) ([]string, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("read open-appsec enrollment secret: %w", err)
	}
	token := strings.TrimSpace(string(data))
	if token == "" || strings.ContainsAny(token, " 	\r\n") {
		return nil, fmt.Errorf("open-appsec enrollment secret is empty or malformed")
	}
	return []string{"AGENT_TOKEN=" + token}, nil
}

func withoutAgentToken(environment []string) []string {
	filtered := make([]string, 0, len(environment))
	for _, entry := range environment {
		if !strings.HasPrefix(entry, "AGENT_TOKEN=") {
			filtered = append(filtered, entry)
		}
	}
	return filtered
}

func command(svc service) (*exec.Cmd, error) {
	args := append([]string(nil), svc.args...)
	var env []string
	if svc.vendor {
		env = []string{"LD_LIBRARY_PATH=/usr/lib:/lib:/usr/lib/cpnano:/opt/waf/openappsec-lib:/opt/waf/nginx-lib", "LD_PRELOAD=/opt/waf/libwafexec.so"}
		if svc.name != "cache" {
			args = append(args, "--filesystem_path=/etc/cp", "--log_files_path=/var/log", startup)
		}
	} else {
		env = []string{"LD_LIBRARY_PATH=/usr/lib:/lib:/usr/lib/cpnano:/opt/waf/openappsec-lib:/opt/waf/nginx-lib"}
	}
	if svc.name == "orchestration" {
		tokenEnv, err := agentTokenEnvironment("/run/secrets/openappsec_agent_token")
		if err != nil {
			return nil, err
		}
		env = append(env, tokenEnv...)
	}
	cmd := exec.Command(svc.path, args...)
	cmd.Env = append(withoutAgentToken(os.Environ()), env...)
	cmd.Stdout, cmd.Stderr = os.Stdout, os.Stderr
	return cmd, nil
}

func waitForAgentDetails(ctx context.Context) error {
	deadline := time.NewTimer(120 * time.Second)
	defer deadline.Stop()
	ticker := time.NewTicker(250 * time.Millisecond)
	defer ticker.Stop()
	path := filepath.Join(confDir, "agent_details.json")
	for {
		if info, err := os.Stat(path); err == nil && info.Size() > 0 {
			return nil
		} else if err != nil && !os.IsNotExist(err) {
			return err
		}
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-deadline.C:
			return fmt.Errorf("orchestration did not persist Fog agent details")
		case <-ticker.C:
		}
	}
}

func removePrometheusSelf(path string) error {
	data, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	var document map[string]json.RawMessage
	if err := json.Unmarshal(data, &document); err != nil {
		return err
	}
	var registered map[string]json.RawMessage
	if err := json.Unmarshal(document["Registered Services"], &registered); err != nil {
		return err
	}
	removed := false
	for id, raw := range registered {
		var info struct {
			Name string `json:"Service name"`
		}
		if err := json.Unmarshal(raw, &info); err != nil {
			return fmt.Errorf("invalid registered service %q: %w", id, err)
		}
		if id == "cp-nano-prometheus" || info.Name == "cp-nano-prometheus" {
			delete(registered, id)
			removed = true
		}
	}
	if !removed {
		return nil
	}
	encoded, err := json.Marshal(registered)
	if err != nil {
		return err
	}
	document["Registered Services"] = encoded
	encoded, err = json.MarshalIndent(document, "", "  ")
	if err != nil {
		return err
	}
	temporary, err := os.CreateTemp(filepath.Dir(path), ".registered-services-")
	if err != nil {
		return err
	}
	name := temporary.Name()
	defer os.Remove(name)
	if err := temporary.Chmod(0600); err != nil {
		_ = temporary.Close()
		return err
	}
	if _, err := temporary.Write(append(encoded, '\n')); err != nil {
		_ = temporary.Close()
		return err
	}
	if err := temporary.Close(); err != nil {
		return err
	}
	return os.Rename(name, path)
}

func excludePrometheusSelf(path string) error {
	deadline := time.Now().Add(60 * time.Second)
	for time.Now().Before(deadline) {
		data, err := os.ReadFile(path)
		if err != nil {
			if os.IsNotExist(err) {
				time.Sleep(250 * time.Millisecond)
				continue
			}
			return err
		}
		var document map[string]json.RawMessage
		if err := json.Unmarshal(data, &document); err != nil {
			time.Sleep(250 * time.Millisecond)
			continue
		}
		var registered map[string]json.RawMessage
		if err := json.Unmarshal(document["Registered Services"], &registered); err != nil {
			time.Sleep(250 * time.Millisecond)
			continue
		}
		removed := false
		for id, raw := range registered {
			var serviceInfo struct {
				Name string `json:"Service name"`
			}
			if err := json.Unmarshal(raw, &serviceInfo); err != nil {
				return fmt.Errorf("invalid registered service %q: %w", id, err)
			}
			if id == "cp-nano-prometheus" || serviceInfo.Name == "cp-nano-prometheus" {
				delete(registered, id)
				removed = true
			}
		}
		if !removed {
			time.Sleep(250 * time.Millisecond)
			continue
		}
		encoded, err := json.Marshal(registered)
		if err != nil {
			return err
		}
		document["Registered Services"] = encoded
		encoded, err = json.MarshalIndent(document, "", "  ")
		if err != nil {
			return err
		}
		if err := os.WriteFile(path, append(encoded, '\n'), 0600); err != nil {
			return err
		}
		return nil
	}
	return fmt.Errorf("orchestration did not register the Prometheus service")
}

func superviseExporter(ctx context.Context, svc service) error {
	backoff := time.Second
	pidPath := filepath.Join(runDir, svc.name+".pid")
	for {
		child, err := command(svc)
		if err != nil {
			return err
		}
		if err := child.Start(); err != nil {
			return fmt.Errorf("starting %s: %w", svc.name, err)
		}
		if err := os.WriteFile(pidPath, []byte(strconv.Itoa(child.Process.Pid)), 0600); err != nil {
			_ = child.Process.Kill()
			return err
		}
		exited := make(chan error, 1)
		go func() { exited <- child.Wait() }()
		select {
		case err := <-exited:
			if ctx.Err() != nil {
				return nil
			}
			log.Printf("vendor Prometheus service exited (%v); restarting in %s", err, backoff)
			if logErr := copyDiagnostics("/var/log/nano_agent/cp-nano-prometheus.dbg*"); logErr != nil {
				log.Printf("Prometheus debug log unavailable: %v", logErr)
			}
			timer := time.NewTimer(backoff)
			select {
			case <-ctx.Done():
				timer.Stop()
				return nil
			case <-timer.C:
			}
			if backoff < 30*time.Second {
				backoff *= 2
				if backoff > 30*time.Second {
					backoff = 30 * time.Second
				}
			}
		case <-ctx.Done():
			_ = child.Process.Signal(syscall.SIGTERM)
			select {
			case <-exited:
			case <-time.After(5 * time.Second):
				_ = child.Process.Kill()
				<-exited
			}
			return nil
		}
	}
}

func supervise(ctx context.Context, bind string) error {
	if err := seedConfig(); err != nil {
		return err
	}

	if err := configureFog(filepath.Join(confDir, "policy.json"), os.Getenv("FOG_ADDRESS")); err != nil {
		return err
	}
	if _, err := os.Stat("/ext/appsec/local_policy.yaml"); err == nil {
		if err := os.Symlink("/ext/appsec/local_policy.yaml", filepath.Join(confDir, "local_policy.yaml")); err != nil && !os.IsExist(err) {
			return err
		}
	} else if !os.IsNotExist(err) {
		return err
	}

	certificateManager, err := configureACME(os.Getenv("WAF_ACME_CONFIG"))
	if err != nil {
		return fmt.Errorf("configure in-image ACME: %w", err)
	}

	var children []*exec.Cmd
	defer func() {
		for _, child := range children {
			_ = child.Process.Signal(syscall.SIGTERM)
		}
	}()
	bridge, err := startDropCounterBridge(filepath.Join(runDir, "drop-counter.sock"))
	if err != nil {
		return fmt.Errorf("start attachment drop counter bridge: %w", err)
	}
	defer bridge.Close()
	server, err := metricsServer(bind, bridge)
	if err != nil {
		return err
	}
	defer server.Close()
	failures := make(chan error, len(services)+1)
	go func() { failures <- fmt.Errorf("metrics: %w", server.run()) }()
	for _, svc := range services {
		if svc.name == "exporter" {
			go func() {
				if err := superviseExporter(ctx, svc); err != nil {
					failures <- err
				}
			}()
			if err := excludePrometheusSelf(filepath.Join(confDir, "orchestrations_registered_services.json")); err != nil {
				return err
			}
			continue
		}
		child, err := command(svc)
		if err != nil {
			return err
		}
		if err := child.Start(); err != nil {
			return fmt.Errorf("starting %s: %w", svc.name, err)
		}
		children = append(children, child)
		go func() {
			err := child.Wait()
			failures <- fmt.Errorf("%s exited: %v", svc.name, err)
		}()
		pidPath := filepath.Join(runDir, svc.name+".pid")
		if err := os.WriteFile(pidPath, []byte(strconv.Itoa(child.Process.Pid)), 0600); err != nil {
			return err
		}
		if svc.name == "orchestration" {
			if err := waitForAgentDetails(ctx); err != nil {
				return err
			}
		}
	}
	if certificateManager != nil {
		go certificateManager.run(ctx)
	}
	select {
	case err := <-failures:
		return err
	case <-ctx.Done():
		for _, child := range children {
			_ = child.Process.Signal(syscall.SIGTERM)
		}
		timer := time.NewTimer(5 * time.Second)
		defer timer.Stop()
		for range children {
			select {
			case <-failures:
			case <-timer.C:
				for _, child := range children {
					_ = child.Process.Kill()
				}
				return nil
			}
		}
		return nil
	}
}

func validMetricsBind(address string) bool {
	ap, err := netip.ParseAddrPort(address)
	return err == nil && ap.Port() >= 1024 && !ap.Addr().IsUnspecified() && !ap.Addr().IsMulticast()
}

func main() {
	if len(os.Args) == 3 && os.Args[1] == "vendor-command" {
		if err := nativeCommand(os.Args[2]); err != nil {
			log.Fatal(err)
		}
		return
	}
	if len(os.Args) == 3 && os.Args[1] == "status" {
		if err := diagnostics(os.Args[2]); err != nil {
			log.Fatal(err)
		}
		return
	}
	if len(os.Args) != 1 {
		log.Fatal("unexpected runtime arguments")
	}
	bind := os.Getenv("WAF_METRICS_BIND")
	if bind == "" {
		bind = "127.0.0.1:9465"
	}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()
	if err := supervise(ctx, bind); err != nil {
		log.Fatal(err)
	}
}
