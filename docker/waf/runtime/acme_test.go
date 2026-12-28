package main

import (
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/pem"
	"errors"
	"math/big"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func testACMEConfig() acmeManifest {
	return acmeManifest{
		Version:              1,
		Email:                "ops@example.test",
		Server:               "letsencrypt",
		AcceptTermsOfService: true,
		RenewInterval:        "1h",
		Certificates: []acmeCertificate{
			{
				Name:    "app-one",
				Domains: []string{"app-one.example.test"},
				Challenge: acmeChallenge{
					Type:    "http-01",
					Webroot: "/var/lib/acme-webroot",
				},
			},
		},
	}
}

func testCertificatePair(t *testing.T, domain string, serial int64) ([]byte, []byte) {
	t.Helper()
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	now := time.Now()
	template := &x509.Certificate{
		SerialNumber:          big.NewInt(serial),
		Subject:               pkix.Name{CommonName: domain},
		DNSNames:              []string{domain},
		NotBefore:             now.Add(-time.Hour),
		NotAfter:              now.Add(30 * 24 * time.Hour),
		KeyUsage:              x509.KeyUsageDigitalSignature,
		ExtKeyUsage:           []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth},
		BasicConstraintsValid: true,
	}
	certificateDER, err := x509.CreateCertificate(rand.Reader, template, template, &key.PublicKey, key)
	if err != nil {
		t.Fatal(err)
	}
	keyDER, err := x509.MarshalECPrivateKey(key)
	if err != nil {
		t.Fatal(err)
	}
	return pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: certificateDER}),
		pem.EncodeToMemory(&pem.Block{Type: "EC PRIVATE KEY", Bytes: keyDER})
}

func newTestACMEManager(t *testing.T, config acmeManifest) (*acmeManager, string, string) {
	t.Helper()
	stateRoot := t.TempDir()
	liveRoot := t.TempDir()
	manager, err := newACMEManager(config, stateRoot, liveRoot)
	if err != nil {
		t.Fatal(err)
	}
	return manager, stateRoot, liveRoot
}

func writePersistentPair(t *testing.T, stateRoot string, certificate, key []byte) {
	t.Helper()
	directory := filepath.Join(stateRoot, "store", "certificates")
	if err := os.MkdirAll(directory, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(directory, "app-one.crt"), certificate, 0644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(directory, "app-one.key"), key, 0600); err != nil {
		t.Fatal(err)
	}
}

func readLivePair(t *testing.T, liveRoot string) ([]byte, []byte) {
	t.Helper()
	certificate, err := os.ReadFile(filepath.Join(liveRoot, "app-one", "fullchain.pem"))
	if err != nil {
		t.Fatal(err)
	}
	key, err := os.ReadFile(filepath.Join(liveRoot, "app-one", "privkey.pem"))
	if err != nil {
		t.Fatal(err)
	}
	return certificate, key
}

func readPersistentPair(t *testing.T, stateRoot string) ([]byte, []byte) {
	t.Helper()
	certificate, err := os.ReadFile(filepath.Join(stateRoot, "store", "certificates", "app-one.crt"))
	if err != nil {
		t.Fatal(err)
	}
	key, err := os.ReadFile(filepath.Join(stateRoot, "store", "certificates", "app-one.key"))
	if err != nil {
		t.Fatal(err)
	}
	return certificate, key
}

func fakeLegoPair(t *testing.T, certificate, key []byte) func(context.Context, []string) error {
	t.Helper()
	return func(_ context.Context, args []string) error {
		path := ""
		for index, argument := range args {
			if argument == "--path" && index+1 < len(args) {
				path = args[index+1]
			}
		}
		if path == "" {
			return errors.New("ACME invocation did not include --path")
		}
		directory := filepath.Join(path, "certificates")
		if err := os.MkdirAll(directory, 0700); err != nil {
			return err
		}
		if err := os.WriteFile(filepath.Join(directory, "app-one.crt"), certificate, 0644); err != nil {
			return err
		}
		return os.WriteFile(filepath.Join(directory, "app-one.key"), key, 0600)
	}
}

func TestLoadACMEManifestValidatesDeclarativeConfiguration(t *testing.T) {
	path := filepath.Join(t.TempDir(), "certificates.json")
	valid := `{
		"version": 1,
		"email": "ops@example.test",
		"server": "letsencrypt",
		"acceptTermsOfService": true,
		"renewInterval": "12h",
		"certificates": [{
			"name": "app-one",
			"domains": ["app-one.example.test"],
			"challenge": {"type": "http-01", "webroot": "/var/lib/acme-webroot"}
		}]
	}`
	if err := os.WriteFile(path, []byte(valid), 0600); err != nil {
		t.Fatal(err)
	}
	config, err := loadACMEManifest(path)
	if err != nil {
		t.Fatal(err)
	}
	if len(config.Certificates) != 1 || config.Certificates[0].Name != "app-one" {
		t.Fatalf("unexpected manifest: %#v", config)
	}

	invalidDocuments := []string{
		`{"version":1,"email":"ops@example.test","acceptTermsOfService":true,"certificates":[],"unexpected":true}`,
		`{"version":1,"email":"ops@example.test","acceptTermsOfService":false,"certificates":[{"name":"app-one","domains":["app-one.example.test"],"challenge":{"type":"http-01","webroot":"/var/lib/acme-webroot"}}]}`,
		`{"version":1,"email":"ops@example.test","acceptTermsOfService":true,"certificates":[{"name":"../escape","domains":["app-one.example.test"],"challenge":{"type":"http-01","webroot":"/var/lib/acme-webroot"}}]}`,
		`{"version":1,"email":"ops@example.test","acceptTermsOfService":true,"certificates":[{"name":"app-one","domains":["app-one.example.test"],"challenge":{"type":"dns-01"}}]}`,
	}
	for _, document := range invalidDocuments {
		if err := os.WriteFile(path, []byte(document), 0600); err != nil {
			t.Fatal(err)
		}
		if _, err := loadACMEManifest(path); err == nil {
			t.Fatalf("invalid manifest was accepted: %s", document)
		}
	}
}

func TestACMEPrepareRestoresPersistentCertificateAfterRestart(t *testing.T) {
	manager, stateRoot, liveRoot := newTestACMEManager(t, testACMEConfig())
	if err := manager.prepare(); err != nil {
		t.Fatal(err)
	}
	certificate, key := testCertificatePair(t, "app-one.example.test", 101)
	writePersistentPair(t, stateRoot, certificate, key)
	if err := manager.prepare(); err != nil {
		t.Fatal(err)
	}
	gotCertificate, gotKey := readLivePair(t, liveRoot)
	if string(gotCertificate) != string(certificate) || string(gotKey) != string(key) {
		t.Fatal("persistent certificate was not restored to the live path")
	}

	if err := os.RemoveAll(liveRoot); err != nil {
		t.Fatal(err)
	}
	restarted, err := newACMEManager(testACMEConfig(), stateRoot, liveRoot)
	if err != nil {
		t.Fatal(err)
	}
	if err := restarted.prepare(); err != nil {
		t.Fatal(err)
	}
	gotCertificate, gotKey = readLivePair(t, liveRoot)
	if string(gotCertificate) != string(certificate) || string(gotKey) != string(key) {
		t.Fatal("container restart did not reuse the persistent certificate")
	}
}

func TestACMERenewalFailureRestoresPreviousLiveAndPersistentPairs(t *testing.T) {
	manager, stateRoot, liveRoot := newTestACMEManager(t, testACMEConfig())
	if err := manager.prepare(); err != nil {
		t.Fatal(err)
	}
	oldCertificate, oldKey := testCertificatePair(t, "app-one.example.test", 201)
	writePersistentPair(t, stateRoot, oldCertificate, oldKey)
	if err := manager.prepare(); err != nil {
		t.Fatal(err)
	}
	newCertificate, newKey := testCertificatePair(t, "app-one.example.test", 202)
	manager.runLego = fakeLegoPair(t, newCertificate, newKey)
	manager.reloadNginx = func() error { return errors.New("reload rejected") }

	if err := manager.runOnce(context.Background()); err == nil {
		t.Fatal("expected the failed reload to be reported")
	}
	gotCertificate, gotKey := readLivePair(t, liveRoot)
	if string(gotCertificate) != string(oldCertificate) || string(gotKey) != string(oldKey) {
		t.Fatal("failed renewal replaced the working live certificate")
	}
	gotCertificate, gotKey = readPersistentPair(t, stateRoot)
	if string(gotCertificate) != string(oldCertificate) || string(gotKey) != string(oldKey) {
		t.Fatal("failed renewal replaced persistent certificate state")
	}
}

func TestACMERenewalSuccessPromotesPairWithoutContainerRestart(t *testing.T) {
	manager, stateRoot, liveRoot := newTestACMEManager(t, testACMEConfig())
	if err := manager.prepare(); err != nil {
		t.Fatal(err)
	}
	oldCertificate, oldKey := testCertificatePair(t, "app-one.example.test", 301)
	writePersistentPair(t, stateRoot, oldCertificate, oldKey)
	if err := manager.prepare(); err != nil {
		t.Fatal(err)
	}
	newCertificate, newKey := testCertificatePair(t, "app-one.example.test", 302)
	manager.runLego = fakeLegoPair(t, newCertificate, newKey)
	reloads := 0
	manager.reloadNginx = func() error {
		reloads++
		return nil
	}

	if err := manager.runOnce(context.Background()); err != nil {
		t.Fatal(err)
	}
	if reloads != 1 {
		t.Fatalf("expected one graceful reload, got %d", reloads)
	}
	gotCertificate, gotKey := readLivePair(t, liveRoot)
	if string(gotCertificate) != string(newCertificate) || string(gotKey) != string(newKey) {
		t.Fatal("successful renewal did not promote the new live pair")
	}
	gotCertificate, gotKey = readPersistentPair(t, stateRoot)
	if string(gotCertificate) != string(newCertificate) || string(gotKey) != string(newKey) {
		t.Fatal("successful renewal did not persist the new pair")
	}
}

func TestACMEInitialIssuanceUsesBootstrapUntilACMESucceeds(t *testing.T) {
	manager, _, liveRoot := newTestACMEManager(t, testACMEConfig())
	if err := manager.prepare(); err != nil {
		t.Fatal(err)
	}
	bootstrapCertificate, _ := readLivePair(t, liveRoot)
	if len(bootstrapCertificate) == 0 {
		t.Fatal("initial startup did not create a bootstrap certificate")
	}
	issuedCertificate, issuedKey := testCertificatePair(t, "app-one.example.test", 401)
	manager.runLego = fakeLegoPair(t, issuedCertificate, issuedKey)
	manager.reloadNginx = func() error { return nil }
	if err := manager.runOnce(context.Background()); err != nil {
		t.Fatal(err)
	}
	gotCertificate, gotKey := readLivePair(t, liveRoot)
	if string(gotCertificate) == string(bootstrapCertificate) {
		t.Fatal("bootstrap certificate was not replaced after issuance")
	}
	if string(gotCertificate) != string(issuedCertificate) || string(gotKey) != string(issuedKey) {
		t.Fatal("issued certificate was not installed")
	}
}

func TestACMEArgumentsUseNativeClientWithoutShell(t *testing.T) {
	manager, _, _ := newTestACMEManager(t, testACMEConfig())
	var arguments []string
	manager.runLego = func(_ context.Context, args []string) error {
		arguments = append([]string(nil), args...)
		return errors.New("stop after argument capture")
	}
	_ = manager.runOnce(context.Background())
	joined := strings.Join(arguments, " ")
	if !strings.Contains(joined, "--http.webroot") || !strings.Contains(joined, "--cert.name") {
		t.Fatalf("missing native ACME challenge or certificate flags: %v", arguments)
	}
	for _, argument := range arguments {
		if argument == "sh" || argument == "bash" || argument == "-c" {
			t.Fatalf("ACME invocation must not use a shell: %v", arguments)
		}
	}
}

func TestConfigureACMERequiresManifestWhenEnabled(t *testing.T) {
	t.Setenv("WAF_ACME_REQUIRED", "true")
	if _, err := configureACME(filepath.Join(t.TempDir(), "missing.json")); err == nil {
		t.Fatal("a required but missing declarative manifest was silently ignored")
	}
}

func TestACMERenewalFailureReloadsRestoredConfiguration(t *testing.T) {
	manager, stateRoot, liveRoot := newTestACMEManager(t, testACMEConfig())
	if err := manager.prepare(); err != nil {
		t.Fatal(err)
	}
	oldCertificate, oldKey := testCertificatePair(t, "app-one.example.test", 501)
	writePersistentPair(t, stateRoot, oldCertificate, oldKey)
	if err := manager.prepare(); err != nil {
		t.Fatal(err)
	}
	newCertificate, newKey := testCertificatePair(t, "app-one.example.test", 502)
	manager.runLego = fakeLegoPair(t, newCertificate, newKey)
	reloads := 0
	manager.reloadNginx = func() error {
		reloads++
		if reloads == 1 {
			return errors.New("reload rejected")
		}
		return nil
	}
	if err := manager.runOnce(context.Background()); err == nil {
		t.Fatal("expected the failed renewal to be reported")
	}
	if reloads != 2 {
		t.Fatalf("expected the restored configuration to be reloaded, got %d reload calls", reloads)
	}
	gotCertificate, gotKey := readLivePair(t, liveRoot)
	if string(gotCertificate) != string(oldCertificate) || string(gotKey) != string(oldKey) {
		t.Fatal("rollback did not restore the previous live pair")
	}
}
