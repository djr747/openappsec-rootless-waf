package main

import (
	"errors"
	"net"
	"os"
	"path/filepath"
	"sync"
	"sync/atomic"
)

const dropCounterMessage = "DROP\n"

type dropCounterBridge struct {
	listener *net.UnixConn
	path     string
	drops    atomic.Uint64
	done     chan struct{}
	close    sync.Once
}

func startDropCounterBridge(path string) (*dropCounterBridge, error) {
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		return nil, err
	}
	if err := os.Remove(path); err != nil && !errors.Is(err, os.ErrNotExist) {
		return nil, err
	}
	listener, err := net.ListenUnixgram("unixgram", &net.UnixAddr{Name: path, Net: "unixgram"})
	if err != nil {
		return nil, err
	}
	if err := os.Chmod(path, 0600); err != nil {
		_ = listener.Close()
		_ = os.Remove(path)
		return nil, err
	}
	bridge := &dropCounterBridge{listener: listener, path: path, done: make(chan struct{})}
	go bridge.readLoop()
	return bridge, nil
}

func (b *dropCounterBridge) readLoop() {
	defer close(b.done)
	buffer := make([]byte, 64)
	for {
		n, _, err := b.listener.ReadFromUnix(buffer)
		if err != nil {
			return
		}
		if string(buffer[:n]) == dropCounterMessage {
			b.drops.Add(1)
		}
	}
}

func (b *dropCounterBridge) Close() error {
	var err error
	b.close.Do(func() {
		err = b.listener.Close()
		<-b.done
		if removeErr := os.Remove(b.path); removeErr != nil && !errors.Is(removeErr, os.ErrNotExist) && err == nil {
			err = removeErr
		}
	})
	return err
}
