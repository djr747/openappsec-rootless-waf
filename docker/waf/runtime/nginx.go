package main

import (
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"strings"
	"time"
)

func runNginx(args ...string) error {
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, "/usr/sbin/nginx", args...)
	for _, e := range os.Environ() {
		if !strings.HasPrefix(e, "LD_PRELOAD=") && !strings.HasPrefix(e, "LD_LIBRARY_PATH=") {
			cmd.Env = append(cmd.Env, e)
		}
	}
	cmd.Env = append(cmd.Env, "LD_LIBRARY_PATH=/usr/lib:/lib:/usr/lib/cpnano:/opt/waf/openappsec-lib:/opt/waf/nginx-lib")
	cmd.Stdout, cmd.Stderr = os.Stdout, os.Stdout
	return cmd.Run()
}

func testNginxForVendor() {
	code := 0
	if err := runNginx("-t"); err != nil {
		code = 1
		var status *exec.ExitError
		if errors.As(err, &status) && status.ExitCode() > 0 {
			code = status.ExitCode()
		}
	}
	// The vendor consumer checks the final numeric line from its old shell command.
	fmt.Println(code)
}

func reloadNginx() error {
	if err := runNginx("-t"); err != nil {
		return fmt.Errorf("refusing to reload invalid nginx configuration: %w", err)
	}
	return runNginx("-s", "reload")
}
