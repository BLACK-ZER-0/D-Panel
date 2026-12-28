package engine

import (
	"sync"
	"sync/atomic"
	"time"
)

// Snapshot is the JSON view of a task returned by the `status` action.
type Snapshot struct {
	ID         string  `json:"id"`
	Method     string  `json:"method"`
	Target     string  `json:"target"`
	Port       int     `json:"port"`
	Threads    int     `json:"threads"`
	Duration   int     `json:"duration"`
	Rate       int     `json:"rate"`
	State      string  `json:"state"`
	Sent       uint64  `json:"sent"`
	Bytes      uint64  `json:"bytes"`
	Errors     uint64  `json:"errors"`
	StartedAt  string  `json:"started_at"`
	ElapsedSec float64 `json:"elapsed_sec"`
}

// Task is a single running (or finished) attack.
type Task struct {
	ID  string
	Cfg Config

	att Attacker

	stopCh   chan struct{}
	stopOnce sync.Once
	wg       sync.WaitGroup
	doneCh   chan struct{}

	sent  atomic.Uint64
	bytes atomic.Uint64
	errs  atomic.Uint64

	started time.Time

	mu      sync.Mutex
	state   string
	endedAt time.Time
}

func newTask(id string, cfg Config, att Attacker) *Task {
	return &Task{
		ID:     id,
		Cfg:    cfg,
		att:    att,
		stopCh: make(chan struct{}),
		doneCh: make(chan struct{}),
		state:  "running",
	}
}

func (t *Task) start() {
	t.started = time.Now()
	for wid := range t.Cfg.Threads {
		t.wg.Add(1)
		go t.worker(wid)
	}
	if t.Cfg.Duration > 0 {
		go func() {
			timer := time.NewTimer(time.Duration(t.Cfg.Duration) * time.Second)
			defer timer.Stop()
			select {
			case <-timer.C:
				t.Stop("done")
			case <-t.stopCh:
			}
		}()
	}
	go func() {
		t.wg.Wait()
		t.att.Close()
		close(t.doneCh)
	}()
}

func (t *Task) worker(wid int) {
	defer t.wg.Done()

	var tick *time.Ticker
	if t.Cfg.Rate > 0 {
		interval := time.Duration(float64(time.Second) * float64(t.Cfg.Threads) / float64(t.Cfg.Rate))
		if interval < time.Microsecond {
			interval = time.Microsecond
		}
		tick = time.NewTicker(interval)
		defer tick.Stop()
	}

	for {
		select {
		case <-t.stopCh:
			return
		default:
		}

		n, err := t.att.Strike(wid)
		if err != nil {
			t.errs.Add(1)
			// Brief back-off so a failing target does not spin the CPU.
			select {
			case <-t.stopCh:
				return
			case <-time.After(20 * time.Millisecond):
			}
		} else {
			t.sent.Add(1)
			t.bytes.Add(uint64(n))
		}

		if tick != nil {
			select {
			case <-t.stopCh:
				return
			case <-tick.C:
			}
		}
	}
}

// Stop ends the task. reason is "stopped" (user request) or "done" (duration
// reached). Safe to call multiple times.
func (t *Task) Stop(reason string) {
	t.stopOnce.Do(func() {
		t.mu.Lock()
		if t.endedAt.IsZero() {
			t.endedAt = time.Now()
			t.state = reason
		}
		t.mu.Unlock()
		close(t.stopCh)
		t.att.Close()
	})
}

// IsActive reports whether the task is still running.
func (t *Task) IsActive() bool {
	t.mu.Lock()
	defer t.mu.Unlock()
	return t.endedAt.IsZero()
}

// State returns the task state string.
func (t *Task) State() string {
	t.mu.Lock()
	defer t.mu.Unlock()
	if t.endedAt.IsZero() {
		return "running"
	}
	return t.state
}

// wait blocks until the task's workers have exited or the timeout elapses.
func (t *Task) wait(timeout time.Duration) bool {
	if timeout <= 0 {
		<-t.doneCh
		return true
	}
	timer := time.NewTimer(timeout)
	defer timer.Stop()
	select {
	case <-t.doneCh:
		return true
	case <-timer.C:
		return false
	}
}

// Snapshot returns a consistent view of the task counters and state.
func (t *Task) Snapshot() Snapshot {
	t.mu.Lock()
	state := "running"
	ended := t.endedAt
	if !ended.IsZero() {
		state = t.state
	}
	t.mu.Unlock()

	end := time.Now()
	if !ended.IsZero() {
		end = ended
	}
	elapsed := end.Sub(t.started).Seconds()
	if elapsed < 0 {
		elapsed = 0
	}

	return Snapshot{
		ID:         t.ID,
		Method:     t.Cfg.Method,
		Target:     t.Cfg.Target,
		Port:       t.Cfg.Port,
		Threads:    t.Cfg.Threads,
		Duration:   t.Cfg.Duration,
		Rate:       t.Cfg.Rate,
		State:      state,
		Sent:       t.sent.Load(),
		Bytes:      t.bytes.Load(),
		Errors:     t.errs.Load(),
		StartedAt:  t.started.Format(time.RFC3339),
		ElapsedSec: elapsed,
	}
}
