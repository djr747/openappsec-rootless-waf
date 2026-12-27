package main

import (
	"encoding/json"
	"fmt"
	"io"
	"net"
	"os"
	"path/filepath"
	"strings"
)

// Local diagnostics require container exec access. They do not listen on a socket.
func diagnostics(action string) error {
	switch action {
	case "ready":
		if err := diagnostics("registration"); err != nil {
			return err
		}
		for _, direction := range []string{"rx", "tx"} {
			matches, err := filepath.Glob("/dev/shm/__cp_nano_" + direction + "_shared_memory_*__")
			if err != nil || len(matches) == 0 {
				return fmt.Errorf("missing %s shared memory", direction)
			}
		}
		return nil
	case "files":
		return listFiles(confDir)
	case "netcheck":
		addrs, err := net.LookupHost("fog")
		if err != nil {
			return fmt.Errorf("fog DNS lookup failed: %w", err)
		}
		for _, a := range addrs {
			fmt.Println("fog ->", a)
		}
		return nil
	case "registration":
		f, err := os.Open(confDir + "/orchestration_status.json")
		if err != nil {
			return err
		}
		defer f.Close()
		var v struct {
			Registration string `json:"Registration status"`
		}
		if err := json.NewDecoder(f).Decode(&v); err != nil {
			return err
		}
		if strings.TrimSpace(v.Registration) != "Succeeded" {
			return fmt.Errorf("Fog registration has not succeeded")
		}
		case "policy-loaded":
		status, err := os.Open(confDir + "/orchestration_status.json")
		if err != nil {
			return err
		}
		var orchestration struct {
			PolicyVersion string `json:"Policy version"`
			UpdateStatus  string `json:"Last update status"`
		}
		err = json.NewDecoder(status).Decode(&orchestration)
		_ = status.Close()
		if err != nil {
			return err
		}
		if strings.TrimSpace(orchestration.PolicyVersion) == "" || !strings.HasPrefix(strings.ToLower(strings.TrimSpace(orchestration.UpdateStatus)), "succeed") {
			return fmt.Errorf("policy update not ready: version=%q status=%q", orchestration.PolicyVersion, orchestration.UpdateStatus)
		}
		config, err := os.ReadFile("/dev/shm/cp_nano_http_attachment_conf")
		if err != nil {
			return err
		}
		var attachment struct {
			InspectionMode int `json:"nginx_inspection_mode"`
		}
		if err := json.Unmarshal(config, &attachment); err != nil {
			return fmt.Errorf("invalid attachment configuration: %w", err)
		}
		// NON_BLOCKING_THREAD is enum value 0 and is the vendor default. Do not
		// treat it as disabled; the end-to-end Prevent assertion validates it.
		if attachment.InspectionMode < 0 || attachment.InspectionMode >= 3 {
			return fmt.Errorf("attachment inspection mode is invalid: %d", attachment.InspectionMode)
		}
		paths, err := filepath.Glob("/var/log/nano_agent/cp-nano-http-transaction-handler.log*")
		if err != nil || len(paths) == 0 {
			return fmt.Errorf("handler logs are not available yet")
		}
		for _, path := range paths {
			data, err := os.ReadFile(path)
			if err != nil {
				return err
			}
			if strings.Contains(string(data), `"eventName": "Web AppSec Policy Loaded Successfully"`) {
				fmt.Println("orchestration applied policy; real handler loaded it; attachment inspection is enabled")
				return nil
			}
		}
		return fmt.Errorf("real handler has not logged successful policy loading")
	case "settings":
		return copyDiagnostic(confDir + "/settings.json")
	case "registered-services":
		return copyDiagnostic(confDir + "/orchestrations_registered_services.json")
	case "ipc":
		for _, direction := range []string{"rx", "tx"} {
			matches, err := filepath.Glob("/dev/shm/__cp_nano_" + direction + "_shared_memory_*__")
			if err != nil || len(matches) == 0 {
				return fmt.Errorf("missing %s shared memory", direction)
			}
		}
	case "origin-log":
		return copyDiagnostic("/tmp/ci-origin.log")
	case "handler-log":
		return copyDiagnostics("/var/log/nano_agent/cp-nano-http-transaction-handler.log*")
	case "attachment-config":
		return copyDiagnostic("/dev/shm/cp_nano_http_attachment_conf")
	case "orchestration-debug":
		return copyDiagnostics("/var/log/nano_agent/cp-nano-orchestration.dbg*")
	case "handler-debug":
		return copyDiagnostics("/var/log/nano_agent/cp-nano-http-transaction-handler.dbg*")
	case "orchestration-status":
		return copyDiagnostic(confDir + "/orchestration_status.json")
	case "policy":
		return copyDiagnostic(confDir + "/policy.json")
	default:
		return fmt.Errorf("unknown diagnostic")
	}
	return nil
}

func listFiles(dir string) error {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return err
	}
	for _, e := range entries {
		info, _ := e.Info()
		size := int64(0)
		if info != nil {
			size = info.Size()
		}
		fmt.Printf("%s %10d %s\n", e.Name(), size, dir)
	}
	return nil
}

func copyDiagnostics(pattern string) error {
	paths, err := filepath.Glob(pattern)
	if err != nil || len(paths) == 0 {
		return fmt.Errorf("requested diagnostics not available")
	}
	for _, path := range paths {
		if err := copyDiagnostic(path); err != nil {
			return err
		}
	}
	return nil
}

func copyDiagnostic(path string) error {
	f, err := os.Open(path)
	if err != nil {
		return err
	}
	defer f.Close()
	_, err = io.Copy(os.Stdout, f)
	return err
}
