// Package engine contains the attack registry, task runner and task manager
// that power the dengine process.
package engine

import (
	"sort"
	"strconv"
	"strings"
	"sync"
)

// Config describes one attack task.
type Config struct {
	Method   string         `json:"method"`
	Target   string         `json:"target"`
	Port     int            `json:"port"`
	Threads  int            `json:"threads"`
	Duration int            `json:"duration"`
	Rate     int            `json:"rate"`
	Options  map[string]any `json:"options"`
}

// IntOpt reads an integer option, accepting JSON numbers or numeric strings.
func (c *Config) IntOpt(key string, def int) int {
	if c.Options == nil {
		return def
	}
	v, ok := c.Options[key]
	if !ok || v == nil {
		return def
	}
	switch n := v.(type) {
	case float64:
		return int(n)
	case int:
		return n
	case int64:
		return int(n)
	case string:
		if i, err := strconv.Atoi(strings.TrimSpace(n)); err == nil {
			return i
		}
	}
	return def
}

// StringOpt reads a string option.
func (c *Config) StringOpt(key, def string) string {
	if c.Options == nil {
		return def
	}
	v, ok := c.Options[key]
	if !ok || v == nil {
		return def
	}
	if s, ok := v.(string); ok {
		return s
	}
	return def
}

// BoolOpt reads a boolean option.
func (c *Config) BoolOpt(key string, def bool) bool {
	if c.Options == nil {
		return def
	}
	v, ok := c.Options[key]
	if !ok || v == nil {
		return def
	}
	switch b := v.(type) {
	case bool:
		return b
	case string:
		switch strings.ToLower(strings.TrimSpace(b)) {
		case "1", "true", "yes", "on":
			return true
		case "0", "false", "no", "off":
			return false
		}
	}
	return def
}

// Attacker is implemented by every attack method.
type Attacker interface {
	// Setup validates the config and prepares sockets/resources.
	Setup(cfg *Config) error
	// Strike performs one unit of work and returns the number of bytes it
	// wrote (0 when the method does not track bytes per strike).
	Strike(wid int) (int, error)
	// Close releases all resources and must unblock any in-flight Strike.
	// It must be safe to call more than once.
	Close()
}

// Entry is a registered method.
type Entry struct {
	Name      string
	NeedsRoot bool
	New       func() Attacker
}

// MethodInfo is the JSON description returned by the `methods` action.
type MethodInfo struct {
	Name      string `json:"name"`
	NeedsRoot bool   `json:"needs_root"`
}

var (
	regMu    sync.RWMutex
	registry = map[string]Entry{}
)

// Register adds a method to the global registry. It is called from init().
func Register(name string, needsRoot bool, newFn func() Attacker) {
	regMu.Lock()
	defer regMu.Unlock()
	registry[strings.ToLower(name)] = Entry{Name: strings.ToLower(name), NeedsRoot: needsRoot, New: newFn}
}

// Lookup returns the registry entry for name.
func Lookup(name string) (Entry, bool) {
	regMu.RLock()
	defer regMu.RUnlock()
	e, ok := registry[strings.ToLower(name)]
	return e, ok
}

// Methods lists every registered method, sorted by name.
func Methods() []MethodInfo {
	regMu.RLock()
	defer regMu.RUnlock()
	out := make([]MethodInfo, 0, len(registry))
	for _, e := range registry {
		out = append(out, MethodInfo{Name: e.Name, NeedsRoot: e.NeedsRoot})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Name < out[j].Name })
	return out
}
