// Command dengine is the DPanel attack engine.
//
// Default mode: reads newline-delimited JSON requests on stdin and writes one
// JSON response per request on stdout. Logs go to stderr.
//
// Daemon mode (-listen): serves the same newline-delimited JSON protocol on a
// loopback TCP address, one connection per client. A shared token (-token)
// must be present in every request.
//
// Request:  {"id": 1, "action": "start", "method": "udp", "target": "127.0.0.1", ...}
// Response: {"id": 1, "ok": true, "task_id": "t-1"}
package main

import (
	"bufio"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"net"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	"dengine/internal/engine"
	_ "dengine/internal/methods"
)

const version = "1.0.0"

type request struct {
	ID       json.RawMessage `json:"id,omitempty"`
	Token    string          `json:"token,omitempty"`
	Action   string          `json:"action"`
	Method   string          `json:"method,omitempty"`
	Target   string          `json:"target,omitempty"`
	Port     int             `json:"port,omitempty"`
	Threads  int             `json:"threads,omitempty"`
	Duration int             `json:"duration,omitempty"`
	Rate     int             `json:"rate,omitempty"`
	Options  map[string]any  `json:"options,omitempty"`
	TaskID   string          `json:"task_id,omitempty"`
}

type response struct {
	ID      json.RawMessage     `json:"id,omitempty"`
	OK      bool                `json:"ok"`
	Error   string              `json:"error,omitempty"`
	Pong    bool                `json:"pong,omitempty"`
	Version string              `json:"version,omitempty"`
	Methods []engine.MethodInfo `json:"methods,omitempty"`
	TaskID  string              `json:"task_id,omitempty"`
	Stopped int                 `json:"stopped,omitempty"`
	Tasks   []engine.Snapshot   `json:"tasks,omitempty"`
	Bye     bool                `json:"bye,omitempty"`
}

func handle(m *engine.Manager, req *request, requiredToken string) response {
	if requiredToken != "" && req.Token != requiredToken {
		return response{OK: false, Error: "unauthorized"}
	}
	switch strings.ToLower(strings.TrimSpace(req.Action)) {
	case "ping":
		return response{OK: true, Pong: true, Version: version}
	case "version":
		return response{OK: true, Version: version}
	case "methods":
		return response{OK: true, Methods: engine.Methods()}
	case "start":
		t, err := m.Start(engine.Config{
			Method:   req.Method,
			Target:   req.Target,
			Port:     req.Port,
			Threads:  req.Threads,
			Duration: req.Duration,
			Rate:     req.Rate,
			Options:  req.Options,
		})
		if err != nil {
			return response{OK: false, Error: err.Error()}
		}
		return response{OK: true, TaskID: t.ID}
	case "stop":
		n, err := m.Stop(req.TaskID)
		if err != nil {
			return response{OK: false, Error: err.Error()}
		}
		return response{OK: true, Stopped: n}
	case "status":
		return response{OK: true, Tasks: m.Status()}
	case "shutdown":
		m.StopAll()
		return response{OK: true, Bye: true}
	default:
		return response{OK: false, Error: fmt.Sprintf("unknown action %q", req.Action)}
	}
}

// serve reads requests from r and writes responses to w until EOF or a
// shutdown request. It returns true when the caller should exit the process.
func serve(mgr *engine.Manager, r interface{ Read([]byte) (int, error) }, w interface{ Write([]byte) (int, error) }, requiredToken string, log bool, exitOnShutdown bool) bool {
	in := bufio.NewScanner(r)
	in.Buffer(make([]byte, 0, 64*1024), 4*1024*1024)
	out := bufio.NewWriter(w)

	for in.Scan() {
		line := strings.TrimSpace(in.Text())
		if line == "" {
			continue
		}

		var req request
		var resp response
		if err := json.Unmarshal([]byte(line), &req); err != nil {
			resp = response{OK: false, Error: "invalid json: " + err.Error()}
		} else {
			resp = handle(mgr, &req, requiredToken)
			resp.ID = req.ID
		}

		b, err := json.Marshal(resp)
		if err != nil {
			b = []byte(`{"ok":false,"error":"failed to encode response"}`)
		}
		_, _ = out.Write(b)
		_ = out.WriteByte('\n')
		_ = out.Flush()

		if log {
			if resp.OK {
				fmt.Fprintf(os.Stderr, "[dengine] %s ok\n", req.Action)
			} else {
				fmt.Fprintf(os.Stderr, "[dengine] %s failed: %s\n", req.Action, resp.Error)
			}
		}

		if resp.Bye {
			if exitOnShutdown {
				// Give the reply a moment to reach the client before exiting.
				go func() {
					time.Sleep(50 * time.Millisecond)
					os.Exit(0)
				}()
			}
			return true
		}
	}
	if err := in.Err(); err != nil && log {
		fmt.Fprintf(os.Stderr, "[dengine] read error: %v\n", err)
	}
	return false
}

func runStdio(mgr *engine.Manager) {
	serve(mgr, os.Stdin, os.Stdout, "", true, false)
	mgr.StopAll()
}

func runDaemon(mgr *engine.Manager, listen, token, announce string) error {
	host, port, err := net.SplitHostPort(listen)
	if err != nil {
		return fmt.Errorf("invalid listen address %q: %w", listen, err)
	}
	if host == "" {
		host = "127.0.0.1"
	}
	if host != "localhost" {
		if ip := net.ParseIP(host); ip == nil || !ip.IsLoopback() {
			return errors.New("listen address must be loopback (e.g. 127.0.0.1:0)")
		}
	}

	ln, err := net.Listen("tcp", net.JoinHostPort(host, port))
	if err != nil {
		return err
	}
	defer ln.Close()

	fmt.Fprintf(os.Stderr, "[dengine] listening on %s\n", ln.Addr())
	if announce != "" {
		info, _ := json.Marshal(map[string]any{
			"addr":    ln.Addr().String(),
			"pid":     os.Getpid(),
			"version": version,
		})
		tmp := announce + ".tmp"
		if err := os.WriteFile(tmp, info, 0o600); err != nil {
			return err
		}
		if err := os.Rename(tmp, announce); err != nil {
			return err
		}
	}

	for {
		conn, err := ln.Accept()
		if err != nil {
			if errors.Is(err, net.ErrClosed) {
				return nil
			}
			continue
		}
		go serve(mgr, conn, conn, token, false, true)
	}
}

func main() {
	showVersion := flag.Bool("version", false, "print version and exit")
	listen := flag.String("listen", "", "serve JSON lines on this loopback address instead of stdio (e.g. 127.0.0.1:0)")
	token := flag.String("token", "", "shared token required in every request when -listen is set")
	announce := flag.String("announce", "", "write {\"addr\",\"pid\"} to this file once listening")
	flag.Usage = func() {
		fmt.Fprintf(os.Stderr, "dengine %s — DPanel attack engine\n\n", version)
		fmt.Fprintf(os.Stderr, "Usage: dengine [-version] [-listen 127.0.0.1:0 -token T -announce FILE]\n")
		fmt.Fprintf(os.Stderr, "Without -listen it reads newline-delimited JSON requests on stdin and\nwrites JSON responses on stdout.\n")
	}
	flag.Parse()

	if *showVersion {
		fmt.Printf("dengine %s\n", version)
		return
	}

	mgr := engine.NewManager()

	sigCh := make(chan os.Signal, 1)
	signal.Notify(sigCh, syscall.SIGINT, syscall.SIGTERM)
	go func() {
		<-sigCh
		mgr.StopAll()
		os.Exit(0)
	}()

	if *listen != "" {
		if err := runDaemon(mgr, *listen, *token, *announce); err != nil {
			fmt.Fprintf(os.Stderr, "[dengine] %v\n", err)
			os.Exit(1)
		}
		return
	}
	runStdio(mgr)
}
