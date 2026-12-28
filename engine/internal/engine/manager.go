package engine

import (
	"errors"
	"fmt"
	"strings"
	"sync"
	"time"
)

const maxRetainedTasks = 200

// Manager owns every task created by the engine process.
type Manager struct {
	mu    sync.Mutex
	seq   uint64
	tasks []*Task
	byID  map[string]*Task
}

// NewManager creates an empty manager.
func NewManager() *Manager {
	return &Manager{byID: make(map[string]*Task)}
}

func defaultPort(method string) int {
	switch method {
	case "dns":
		return 53
	case "tls":
		return 443
	case "amp", "icmp":
		return 0
	default:
		return 80
	}
}

// Start validates cfg, sets up the attacker and launches the workers.
func (m *Manager) Start(cfg Config) (*Task, error) {
	cfg.Method = strings.ToLower(strings.TrimSpace(cfg.Method))
	entry, ok := Lookup(cfg.Method)
	if !ok {
		return nil, fmt.Errorf("unknown method %q (run `methods` for the list)", cfg.Method)
	}

	cfg.Target = strings.TrimSpace(cfg.Target)
	if cfg.Target == "" {
		return nil, errors.New("target is required")
	}

	if cfg.Port == 0 {
		cfg.Port = defaultPort(cfg.Method)
	}
	if cfg.Port < 0 || cfg.Port > 65535 {
		return nil, fmt.Errorf("invalid port %d", cfg.Port)
	}
	if cfg.Port == 0 && cfg.Method != "icmp" && cfg.Method != "amp" {
		return nil, fmt.Errorf("port is required for method %s", cfg.Method)
	}

	if cfg.Threads <= 0 {
		cfg.Threads = 4
	}
	if cfg.Threads > 1024 {
		cfg.Threads = 1024
	}
	if cfg.Duration < 0 {
		cfg.Duration = 0
	}
	if cfg.Rate < 0 {
		cfg.Rate = 0
	}
	if cfg.Options == nil {
		cfg.Options = map[string]any{}
	}

	att := entry.New()
	if err := att.Setup(&cfg); err != nil {
		return nil, err
	}

	m.mu.Lock()
	m.seq++
	id := fmt.Sprintf("t-%d", m.seq)
	t := newTask(id, cfg, att)
	m.tasks = append(m.tasks, t)
	m.byID[id] = t
	m.pruneLocked()
	m.mu.Unlock()

	t.start()
	return t, nil
}

// pruneLocked drops the oldest finished tasks once the history grows too big.
func (m *Manager) pruneLocked() {
	if len(m.tasks) <= maxRetainedTasks {
		return
	}
	kept := make([]*Task, 0, len(m.tasks))
	excess := len(m.tasks) - maxRetainedTasks
	for _, t := range m.tasks {
		if excess > 0 && !t.IsActive() {
			delete(m.byID, t.ID)
			excess--
			continue
		}
		kept = append(kept, t)
	}
	m.tasks = kept
}

// Stop stops the task with the given ID. The special ID "all" stops every
// active task and returns how many were stopped.
func (m *Manager) Stop(id string) (int, error) {
	id = strings.TrimSpace(id)
	if id == "" {
		return 0, errors.New("task_id is required")
	}

	if strings.EqualFold(id, "all") {
		m.mu.Lock()
		tasks := append([]*Task(nil), m.tasks...)
		m.mu.Unlock()
		n := 0
		for _, t := range tasks {
			if t.IsActive() {
				t.Stop("stopped")
				t.wait(3 * time.Second)
				n++
			}
		}
		if n == 0 {
			return 0, errors.New("no active tasks")
		}
		return n, nil
	}

	m.mu.Lock()
	t, ok := m.byID[id]
	m.mu.Unlock()
	if !ok {
		return 0, fmt.Errorf("unknown task %q", id)
	}
	if !t.IsActive() {
		return 0, fmt.Errorf("task %s is not running (state=%s)", id, t.State())
	}
	t.Stop("stopped")
	t.wait(3 * time.Second)
	return 1, nil
}

// Status returns snapshots of every task, oldest first.
func (m *Manager) Status() []Snapshot {
	m.mu.Lock()
	tasks := append([]*Task(nil), m.tasks...)
	m.mu.Unlock()
	out := make([]Snapshot, 0, len(tasks))
	for _, t := range tasks {
		out = append(out, t.Snapshot())
	}
	return out
}

// StopAll stops every active task without waiting for workers.
func (m *Manager) StopAll() {
	m.mu.Lock()
	tasks := append([]*Task(nil), m.tasks...)
	m.mu.Unlock()
	for _, t := range tasks {
		if t.IsActive() {
			t.Stop("stopped")
		}
	}
}

// ActiveCount returns the number of tasks still running.
func (m *Manager) ActiveCount() int {
	m.mu.Lock()
	tasks := append([]*Task(nil), m.tasks...)
	m.mu.Unlock()
	n := 0
	for _, t := range tasks {
		if t.IsActive() {
			n++
		}
	}
	return n
}
