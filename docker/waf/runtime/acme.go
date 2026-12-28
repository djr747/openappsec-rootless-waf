package main

import (
	"bytes"
	"context"
	"crypto"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/json"
	"encoding/pem"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"log"
	"math/big"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

const (
	defaultACMEConfigPath = "/etc/waf/acme/certificates.json"
	defaultACMEStateRoot  = "/var/lib/waf/acme"
	defaultACMLiveRoot    = "/etc/waf/certs"
	defaultACMEWebroot    = "/var/lib/acme-webroot"
)

var acmeCertificateName = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`)

type acmeManifest struct {
	Version              int               `json:"version"`
	Email                string            `json:"email"`
	Server               string            `json:"server"`
	AcceptTermsOfService bool              `json:"acceptTermsOfService"`
	RenewInterval        string            `json:"renewInterval"`
	Certificates         []acmeCertificate `json:"certificates"`
}

type acmeCertificate struct {
	Name      string        `json:"name"`
	Domains   []string      `json:"domains"`
	KeyType   string        `json:"keyType"`
	Challenge acmeChallenge `json:"challenge"`
}

type acmeChallenge struct {
	Type            string `json:"type"`
	Webroot         string `json:"webroot"`
	Provider        string `json:"provider"`
	CredentialsFile string `json:"credentialsFile"`
}

type acmeManager struct {
	config      acmeManifest
	stateRoot   string
	liveRoot    string
	legoPath    string
	now         func() time.Time
	runLego     func(context.Context, []string) error
	reloadNginx func() error
}

type liveLinkState struct {
	target string
	exists bool
}

func validateAbsolutePath(path string) bool {
	return path != "" && path != "/" && filepath.IsAbs(path) && filepath.Clean(path) == path && !strings.ContainsRune(path, '\x00')
}

func validateACMEDomain(domain string) bool {
	return domain != "" && !strings.ContainsAny(domain, " \t\r\n/\\") && !strings.Contains(domain, "..") && domain != "*" && domain != "*."
}

func validateACMEManifest(config *acmeManifest) error {
	if config.Version != 1 {
		return fmt.Errorf("acme manifest version must be 1")
	}
	if config.Email == "" || strings.ContainsAny(config.Email, " \t\r\n") {
		return fmt.Errorf("acme email must be a non-empty single-line value")
	}
	if config.Server == "" {
		config.Server = "letsencrypt"
	}
	if strings.ContainsAny(config.Server, " \t\r\n") {
		return fmt.Errorf("acme server must be a shortcode or URL without whitespace")
	}
	if config.RenewInterval == "" {
		config.RenewInterval = "12h"
	}
	interval, err := time.ParseDuration(config.RenewInterval)
	if err != nil || interval <= 0 {
		return fmt.Errorf("acme renewInterval must be a positive duration")
	}
	if len(config.Certificates) > 0 && !config.AcceptTermsOfService {
		return fmt.Errorf("acme acceptTermsOfService must be true before requesting certificates")
	}
	allowedKeyTypes := map[string]bool{
		"EC256": true, "EC384": true, "RSA2048": true, "RSA3072": true,
		"RSA4096": true, "RSA8192": true, "MLDSA44": true, "MLDSA65": true, "MLDSA87": true,
	}
	names := make(map[string]bool)
	for index := range config.Certificates {
		certificate := &config.Certificates[index]
		if !acmeCertificateName.MatchString(certificate.Name) || names[certificate.Name] {
			return fmt.Errorf("acme certificate name %q is invalid or duplicated", certificate.Name)
		}
		names[certificate.Name] = true
		if len(certificate.Domains) == 0 {
			return fmt.Errorf("acme certificate %q must contain at least one domain", certificate.Name)
		}
		domains := make(map[string]bool)
		for _, domain := range certificate.Domains {
			if !validateACMEDomain(domain) || domains[domain] {
				return fmt.Errorf("acme certificate %q contains an invalid or duplicated domain", certificate.Name)
			}
			domains[domain] = true
		}
		if certificate.KeyType == "" {
			certificate.KeyType = "EC384"
		}
		if !allowedKeyTypes[certificate.KeyType] {
			return fmt.Errorf("acme certificate %q has unsupported key type %q", certificate.Name, certificate.KeyType)
		}
		switch certificate.Challenge.Type {
		case "http-01":
			if certificate.Challenge.Provider != "" || certificate.Challenge.CredentialsFile != "" {
				return fmt.Errorf("acme HTTP-01 certificate %q cannot use DNS provider settings", certificate.Name)
			}
			if certificate.Challenge.Webroot == "" {
				certificate.Challenge.Webroot = defaultACMEWebroot
			}
			if !validateAbsolutePath(certificate.Challenge.Webroot) {
				return fmt.Errorf("acme HTTP-01 webroot for %q must be a clean absolute path", certificate.Name)
			}
		case "dns-01":
			if certificate.Challenge.Provider == "" || strings.ContainsAny(certificate.Challenge.Provider, " \t\r\n") {
				return fmt.Errorf("acme DNS-01 certificate %q needs a provider", certificate.Name)
			}
			if certificate.Challenge.Webroot != "" {
				return fmt.Errorf("acme DNS-01 certificate %q cannot use an HTTP webroot", certificate.Name)
			}
			if certificate.Challenge.CredentialsFile != "" && !validateAbsolutePath(certificate.Challenge.CredentialsFile) {
				return fmt.Errorf("acme DNS-01 credentials for %q must be a clean absolute path", certificate.Name)
			}
		default:
			return fmt.Errorf("acme certificate %q has unsupported challenge type %q", certificate.Name, certificate.Challenge.Type)
		}
	}
	return nil
}

func loadACMEManifest(path string) (acmeManifest, error) {
	var config acmeManifest
	file, err := os.Open(path)
	if err != nil {
		return config, err
	}
	defer file.Close()
	decoder := json.NewDecoder(file)
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&config); err != nil {
		return config, fmt.Errorf("parse ACME manifest: %w", err)
	}
	if err := decoder.Decode(&struct{}{}); err != io.EOF {
		if err == nil {
			return config, fmt.Errorf("parse ACME manifest: multiple JSON documents")
		}
		return config, fmt.Errorf("parse ACME manifest: %w", err)
	}
	if err := validateACMEManifest(&config); err != nil {
		return config, err
	}
	return config, nil
}

func newACMEManager(config acmeManifest, stateRoot, liveRoot string) (*acmeManager, error) {
	if err := validateACMEManifest(&config); err != nil {
		return nil, err
	}
	if !validateAbsolutePath(stateRoot) || !validateAbsolutePath(liveRoot) {
		return nil, fmt.Errorf("ACME state and live roots must be clean absolute paths")
	}
	manager := &acmeManager{
		config:    config,
		stateRoot: stateRoot,
		liveRoot:  liveRoot,
		legoPath:  "/usr/local/bin/lego",
		now:       time.Now,
	}
	manager.runLego = manager.executeLego
	manager.reloadNginx = reloadNginx
	return manager, nil
}

func (m *acmeManager) executeLego(ctx context.Context, args []string) error {
	command := exec.CommandContext(ctx, m.legoPath, args...)
	command.Stdout, command.Stderr = os.Stdout, os.Stderr
	for _, entry := range os.Environ() {
		if strings.HasPrefix(entry, "AGENT_TOKEN=") || strings.HasPrefix(entry, "LD_PRELOAD=") || strings.HasPrefix(entry, "LD_LIBRARY_PATH=") {
			continue
		}
		command.Env = append(command.Env, entry)
	}
	return command.Run()
}

func (m *acmeManager) legoArguments(certificate acmeCertificate, workRoot string) []string {
	args := []string{
		"--log.format", "text", "run",
		"--path", workRoot,
		"--cert.name", certificate.Name,
		"--email", m.config.Email,
		"--server", m.config.Server,
		"--accept-tos",
		"--key-type", certificate.KeyType,
	}
	for _, domain := range certificate.Domains {
		args = append(args, "--domains", domain)
	}
	switch certificate.Challenge.Type {
	case "http-01":
		args = append(args, "--http", "--http.webroot", certificate.Challenge.Webroot)
	case "dns-01":
		args = append(args, "--dns", certificate.Challenge.Provider)
		if certificate.Challenge.CredentialsFile != "" {
			args = append(args, "--env-file", certificate.Challenge.CredentialsFile)
		}
	}
	return args
}

func (m *acmeManager) storeLink() string {
	return filepath.Join(m.stateRoot, "store")
}

func (m *acmeManager) newVersionDirAt(parent, prefix string) (string, error) {
	if err := os.MkdirAll(parent, 0700); err != nil {
		return "", err
	}
	temporary, err := os.CreateTemp(parent, prefix)
	if err != nil {
		return "", err
	}
	path := temporary.Name()
	if err := temporary.Close(); err != nil {
		return "", err
	}
	if err := os.Remove(path); err != nil {
		return "", err
	}
	if err := os.Mkdir(path, 0700); err != nil {
		return "", err
	}
	return path, nil
}

func (m *acmeManager) newVersionDir(prefix string) (string, error) {
	return m.newVersionDirAt(filepath.Join(m.stateRoot, "versions"), prefix)
}

func replaceSymlink(linkPath, target string) error {
	if !filepath.IsAbs(target) {
		return fmt.Errorf("symlink target must be absolute: %s", target)
	}
	directory := filepath.Dir(linkPath)
	relative, err := filepath.Rel(directory, target)
	if err != nil || relative == ".." || strings.HasPrefix(relative, ".."+string(filepath.Separator)) {
		return fmt.Errorf("symlink target is outside %s", directory)
	}
	temporary, err := os.CreateTemp(directory, ".waf-link-")
	if err != nil {
		return err
	}
	temporaryPath := temporary.Name()
	if err := temporary.Close(); err != nil {
		return err
	}
	if err := os.Remove(temporaryPath); err != nil {
		return err
	}
	defer os.Remove(temporaryPath)
	if err := os.Symlink(relative, temporaryPath); err != nil {
		return err
	}
	return os.Rename(temporaryPath, linkPath)
}

func (m *acmeManager) activateStore(target string) error {
	if _, err := os.Stat(target); err != nil {
		return err
	}
	return replaceSymlink(m.storeLink(), target)
}

func (m *acmeManager) ensureStore() error {
	if _, err := os.Lstat(m.storeLink()); err == nil {
		return nil
	} else if !os.IsNotExist(err) {
		return err
	}
	initial, err := m.newVersionDir("initial-")
	if err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Join(initial, "certificates"), 0700); err != nil {
		return err
	}
	return m.activateStore(initial)
}

func (m *acmeManager) storeDirectory() (string, error) {
	if err := m.ensureStore(); err != nil {
		return "", err
	}
	info, err := os.Lstat(m.storeLink())
	if err != nil {
		return "", err
	}
	if info.Mode()&os.ModeSymlink == 0 {
		if !info.IsDir() {
			return "", fmt.Errorf("ACME store is not a directory or symlink")
		}
		return m.storeLink(), nil
	}
	target, err := os.Readlink(m.storeLink())
	if err != nil {
		return "", err
	}
	if !filepath.IsAbs(target) {
		target = filepath.Join(m.stateRoot, target)
	}
	info, err = os.Stat(target)
	if err != nil {
		return "", err
	}
	if !info.IsDir() {
		return "", fmt.Errorf("ACME store target is not a directory")
	}
	return target, nil
}

func copyACMEState(source, destination string) error {
	return filepath.WalkDir(source, func(path string, entry fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		relative, err := filepath.Rel(source, path)
		if err != nil {
			return err
		}
		if relative == "." {
			return nil
		}
		target := filepath.Join(destination, relative)
		if entry.Type()&os.ModeSymlink != 0 {
			return fmt.Errorf("ACME state contains an unsupported symlink: %s", path)
		}
		if entry.IsDir() {
			return os.MkdirAll(target, 0700)
		}
		if !entry.Type().IsRegular() {
			return fmt.Errorf("ACME state contains a non-regular file: %s", path)
		}
		input, err := os.Open(path)
		if err != nil {
			return err
		}
		defer input.Close()
		output, err := os.OpenFile(target, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
		if err != nil {
			return err
		}
		_, copyErr := io.Copy(output, input)
		closeErr := output.Close()
		if copyErr != nil {
			return copyErr
		}
		if closeErr != nil {
			return closeErr
		}
		return os.Chmod(target, 0600)
	})
}

func readACMEPair(directory, name string) ([]byte, []byte, bool, error) {
	certificatePath := filepath.Join(directory, "certificates", name+".crt")
	keyPath := filepath.Join(directory, "certificates", name+".key")
	certificate, certificateErr := os.ReadFile(certificatePath)
	key, keyErr := os.ReadFile(keyPath)
	if os.IsNotExist(certificateErr) && os.IsNotExist(keyErr) {
		return nil, nil, false, nil
	}
	if certificateErr != nil {
		return nil, nil, false, certificateErr
	}
	if keyErr != nil {
		return nil, nil, false, keyErr
	}
	return certificate, key, true, nil
}

func parseACMECertificate(certificatePEM, keyPEM []byte) (*x509.Certificate, error) {
	certificateBlock, _ := pem.Decode(certificatePEM)
	if certificateBlock == nil || certificateBlock.Type != "CERTIFICATE" {
		return nil, fmt.Errorf("certificate is not PEM encoded")
	}
	certificate, err := x509.ParseCertificate(certificateBlock.Bytes)
	if err != nil {
		return nil, err
	}
	keyBlock, _ := pem.Decode(keyPEM)
	if keyBlock == nil {
		return nil, fmt.Errorf("private key is not PEM encoded")
	}
	var privateKey any
	if key, err := x509.ParsePKCS1PrivateKey(keyBlock.Bytes); err == nil {
		privateKey = key
	} else if key, err := x509.ParsePKCS8PrivateKey(keyBlock.Bytes); err == nil {
		privateKey = key
	} else if key, err := x509.ParseECPrivateKey(keyBlock.Bytes); err == nil {
		privateKey = key
	} else {
		return nil, fmt.Errorf("private key has an unsupported format")
	}
	provider, ok := privateKey.(interface{ Public() crypto.PublicKey })
	if !ok {
		return nil, fmt.Errorf("private key does not expose a public key")
	}
	certificatePublic, err := x509.MarshalPKIXPublicKey(certificate.PublicKey)
	if err != nil {
		return nil, err
	}
	privatePublic, err := x509.MarshalPKIXPublicKey(provider.Public())
	if err != nil {
		return nil, err
	}
	if !bytes.Equal(certificatePublic, privatePublic) {
		return nil, fmt.Errorf("certificate and private key do not match")
	}
	return certificate, nil
}

func certificateMatchesDomains(certificate *x509.Certificate, domains []string) bool {
	for _, domain := range domains {
		if strings.Contains(domain, "*") {
			found := false
			for _, name := range certificate.DNSNames {
				if strings.EqualFold(name, domain) {
					found = true
					break
				}
			}
			if !found {
				return false
			}
			continue
		}
		if ip := net.ParseIP(domain); ip != nil {
			found := false
			for _, certificateIP := range certificate.IPAddresses {
				if certificateIP.Equal(ip) {
					found = true
					break
				}
			}
			if !found {
				return false
			}
			continue
		}
		if err := certificate.VerifyHostname(domain); err != nil {
			return false
		}
	}
	return true
}

func validateACMEPair(certificatePEM, keyPEM []byte, domains []string, now time.Time, requireCurrent bool) error {
	certificate, err := parseACMECertificate(certificatePEM, keyPEM)
	if err != nil {
		return err
	}
	if !certificateMatchesDomains(certificate, domains) {
		return fmt.Errorf("certificate does not cover all declarative domains")
	}
	if requireCurrent && (now.Before(certificate.NotBefore) || !now.Before(certificate.NotAfter)) {
		return fmt.Errorf("certificate is not currently valid")
	}
	return nil
}

func certificateValidNow(certificate *x509.Certificate, now time.Time) bool {
	return !now.Before(certificate.NotBefore.Add(-5*time.Minute)) && now.Before(certificate.NotAfter)
}

func (m *acmeManager) bootstrapPair(certificate acmeCertificate) ([]byte, []byte, error) {
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		return nil, nil, err
	}
	serial, err := rand.Int(rand.Reader, new(big.Int).Lsh(big.NewInt(1), 128))
	if err != nil {
		return nil, nil, err
	}
	now := m.now()
	template := &x509.Certificate{
		SerialNumber:          serial,
		Subject:               pkix.Name{CommonName: certificate.Domains[0]},
		NotBefore:             now.Add(-5 * time.Minute),
		NotAfter:              now.Add(24 * time.Hour),
		KeyUsage:              x509.KeyUsageDigitalSignature,
		ExtKeyUsage:           []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth},
		BasicConstraintsValid: true,
	}
	for _, domain := range certificate.Domains {
		if ip := net.ParseIP(domain); ip != nil {
			template.IPAddresses = append(template.IPAddresses, ip)
		} else {
			template.DNSNames = append(template.DNSNames, domain)
		}
	}
	certificateDER, err := x509.CreateCertificate(rand.Reader, template, template, &key.PublicKey, key)
	if err != nil {
		return nil, nil, err
	}
	keyDER, err := x509.MarshalECPrivateKey(key)
	if err != nil {
		return nil, nil, err
	}
	return pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: certificateDER}),
		pem.EncodeToMemory(&pem.Block{Type: "EC PRIVATE KEY", Bytes: keyDER}), nil
}

func writeACMEPair(directory, certificateName, keyName string, certificate, key []byte) error {
	if err := os.MkdirAll(directory, 0700); err != nil {
		return err
	}
	if err := os.WriteFile(filepath.Join(directory, certificateName), certificate, 0644); err != nil {
		return err
	}
	if err := os.Chmod(filepath.Join(directory, certificateName), 0644); err != nil {
		return err
	}
	if err := os.WriteFile(filepath.Join(directory, keyName), key, 0600); err != nil {
		return err
	}
	return os.Chmod(filepath.Join(directory, keyName), 0600)
}

func (m *acmeManager) writeLiveVersion(name string, certificate, key []byte) (string, error) {
	version, err := m.newVersionDirAt(filepath.Join(m.liveRoot, ".versions"), name+"-")
	if err != nil {
		return "", err
	}
	if err := writeACMEPair(version, "fullchain.pem", "privkey.pem", certificate, key); err != nil {
		return "", err
	}
	return version, nil
}

func (m *acmeManager) swapLive(name, version string) (liveLinkState, error) {
	linkPath := filepath.Join(m.liveRoot, name)
	previous := liveLinkState{}
	info, err := os.Lstat(linkPath)
	if err == nil {
		if info.Mode()&os.ModeSymlink == 0 {
			return previous, fmt.Errorf("live certificate path %s is not a managed symlink", linkPath)
		}
		target, err := os.Readlink(linkPath)
		if err != nil {
			return previous, err
		}
		if !filepath.IsAbs(target) {
			target = filepath.Join(m.liveRoot, target)
		}
		previous = liveLinkState{target: target, exists: true}
	} else if !os.IsNotExist(err) {
		return previous, err
	}
	if err := replaceSymlink(linkPath, version); err != nil {
		return previous, err
	}
	return previous, nil
}

func (m *acmeManager) restoreLive(name string, previous liveLinkState) error {
	linkPath := filepath.Join(m.liveRoot, name)
	if !previous.exists {
		info, err := os.Lstat(linkPath)
		if os.IsNotExist(err) {
			return nil
		}
		if err != nil {
			return err
		}
		if info.Mode()&os.ModeSymlink == 0 {
			return fmt.Errorf("live certificate path %s is not a managed symlink", linkPath)
		}
		return os.Remove(linkPath)
	}
	return replaceSymlink(linkPath, previous.target)
}

func (m *acmeManager) installLivePair(name string, certificate, key []byte) error {
	version, err := m.writeLiveVersion(name, certificate, key)
	if err != nil {
		return err
	}
	_, err = m.swapLive(name, version)
	return err
}

func (m *acmeManager) prepare() error {
	if len(m.config.Certificates) == 0 {
		return nil
	}
	if err := os.MkdirAll(filepath.Join(m.liveRoot, ".versions"), 0700); err != nil {
		return err
	}
	store, err := m.storeDirectory()
	if err != nil {
		return err
	}
	for _, certificate := range m.config.Certificates {
		certificatePEM, keyPEM, exists, err := readACMEPair(store, certificate.Name)
		if err != nil {
			return fmt.Errorf("read persistent certificate %s: %w", certificate.Name, err)
		}
		if exists {
			parsed, err := parseACMECertificate(certificatePEM, keyPEM)
			if err != nil {
				return fmt.Errorf("persistent certificate %s is invalid: %w", certificate.Name, err)
			}
			if !certificateMatchesDomains(parsed, certificate.Domains) {
				return fmt.Errorf("persistent certificate %s does not cover the declarative domains", certificate.Name)
			}
			if certificateValidNow(parsed, m.now()) {
				if err := m.installLivePair(certificate.Name, certificatePEM, keyPEM); err != nil {
					return fmt.Errorf("restore live certificate %s: %w", certificate.Name, err)
				}
				continue
			}
			log.Printf("ACME certificate %s is expired; using a temporary bootstrap pair while renewal runs", certificate.Name)
		}
		certificatePEM, keyPEM, err = m.bootstrapPair(certificate)
		if err != nil {
			return fmt.Errorf("create bootstrap certificate %s: %w", certificate.Name, err)
		}
		if err := m.installLivePair(certificate.Name, certificatePEM, keyPEM); err != nil {
			return fmt.Errorf("install bootstrap certificate %s: %w", certificate.Name, err)
		}
		log.Printf("ACME certificate %s is using a temporary bootstrap pair until initial issuance succeeds", certificate.Name)
	}
	return nil
}

func (m *acmeManager) runCertificate(ctx context.Context, certificate acmeCertificate) (returnErr error) {
	store, err := m.storeDirectory()
	if err != nil {
		return err
	}
	work, err := m.newVersionDir("work-")
	if err != nil {
		return err
	}
	keepWork := false
	defer func() {
		if !keepWork {
			if err := os.RemoveAll(work); err != nil && returnErr == nil {
				returnErr = err
			}
		}
	}()
	if err := copyACMEState(store, work); err != nil {
		return fmt.Errorf("stage ACME state for %s: %w", certificate.Name, err)
	}
	if err := m.runLego(ctx, m.legoArguments(certificate, work)); err != nil {
		return fmt.Errorf("lego run for %s: %w", certificate.Name, err)
	}
	newCertificate, newKey, exists, err := readACMEPair(work, certificate.Name)
	if err != nil {
		return fmt.Errorf("read renewed certificate %s: %w", certificate.Name, err)
	}
	if !exists {
		return fmt.Errorf("lego completed without a certificate pair for %s", certificate.Name)
	}
	oldCertificate, oldKey, _, err := readACMEPair(store, certificate.Name)
	if err != nil {
		return fmt.Errorf("read current certificate %s: %w", certificate.Name, err)
	}
	if bytes.Equal(oldCertificate, newCertificate) && bytes.Equal(oldKey, newKey) {
		if err := m.activateStore(work); err != nil {
			return fmt.Errorf("commit ACME state for %s: %w", certificate.Name, err)
		}
		keepWork = true
		return nil
	}
	if err := validateACMEPair(newCertificate, newKey, certificate.Domains, m.now(), true); err != nil {
		return fmt.Errorf("validate renewed certificate %s: %w", certificate.Name, err)
	}
	version, err := m.writeLiveVersion(certificate.Name, newCertificate, newKey)
	if err != nil {
		return err
	}
	previous, err := m.swapLive(certificate.Name, version)
	if err != nil {
		return err
	}
	if err := m.reloadNginx(); err != nil {
		restoreErr := m.restoreLive(certificate.Name, previous)
		var reloadErr error
		if restoreErr == nil {
			reloadErr = m.reloadNginx()
		}
		return errors.Join(fmt.Errorf("reload NGINX after renewing %s: %w", certificate.Name, err), restoreErr, reloadErr)
	}
	if err := m.activateStore(work); err != nil {
		restoreErr := m.restoreLive(certificate.Name, previous)
		reloadErr := m.reloadNginx()
		return errors.Join(fmt.Errorf("commit renewed certificate %s: %w", certificate.Name, err), restoreErr, reloadErr)
	}
	keepWork = true
	return nil
}

func (m *acmeManager) runOnce(ctx context.Context) error {
	var result error
	for _, certificate := range m.config.Certificates {
		if err := m.runCertificate(ctx, certificate); err != nil {
			log.Printf("ACME certificate %s: %v", certificate.Name, err)
			result = errors.Join(result, err)
		}
	}
	return result
}

func (m *acmeManager) run(ctx context.Context) {
	if len(m.config.Certificates) == 0 {
		return
	}
	interval, _ := time.ParseDuration(m.config.RenewInterval)
	retry := time.Minute
	if retry > interval {
		retry = interval
	}
	for {
		err := m.runOnce(ctx)
		wait := interval
		if err != nil {
			if ctx.Err() != nil {
				return
			}
			log.Printf("ACME renewal attempt failed; retrying in %s", retry)
			wait = retry
			retry *= 2
			if retry > interval {
				retry = interval
			}
		} else {
			retry = time.Minute
			if retry > interval {
				retry = interval
			}
		}
		timer := time.NewTimer(wait)
		select {
		case <-ctx.Done():
			if !timer.Stop() {
				select {
				case <-timer.C:
				default:
				}
			}
			return
		case <-timer.C:
		}
	}
}

func configureACME(configPath string) (*acmeManager, error) {
	if configPath == "" {
		configPath = defaultACMEConfigPath
	}
	config, err := loadACMEManifest(configPath)
	if os.IsNotExist(err) {
		if os.Getenv("WAF_ACME_REQUIRED") == "true" {
			return nil, fmt.Errorf("required declarative ACME manifest %s does not exist", configPath)
		}
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	manager, err := newACMEManager(config, defaultACMEStateRoot, defaultACMLiveRoot)
	if err != nil {
		return nil, err
	}
	if err := manager.prepare(); err != nil {
		return nil, err
	}
	return manager, nil
}
