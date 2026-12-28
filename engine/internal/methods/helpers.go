package methods

import (
	"fmt"
	"net"
	"sync"

	"dengine/internal/netutil"
)

func clampInt(v, lo, hi int) int {
	if v < lo {
		return lo
	}
	if v > hi {
		return hi
	}
	return v
}

func resolveUDP(target string, port int) (*net.UDPAddr, error) {
	host := netutil.ResolveHost(target)
	addr, err := net.ResolveUDPAddr("udp", netutil.JoinHostPort(host, port))
	if err != nil {
		return nil, fmt.Errorf("resolve %s: %w", target, err)
	}
	return addr, nil
}

// udpPool keeps one unconnected UDP socket per worker goroutine. WriteTo is
// used instead of a connected socket so ICMP port-unreachable replies do not
// surface as write errors.
type udpPool struct {
	addr    *net.UDPAddr
	network string
	mu      sync.Mutex
	conns   []*net.UDPConn
	closed  bool
}

func newUDPPool(addr *net.UDPAddr) *udpPool {
	network := "udp"
	if addr.IP != nil {
		if addr.IP.To4() != nil {
			network = "udp4"
		} else {
			network = "udp6"
		}
	}
	return &udpPool{addr: addr, network: network}
}

func (p *udpPool) get(wid int) (*net.UDPConn, error) {
	p.mu.Lock()
	defer p.mu.Unlock()
	if p.closed {
		return nil, net.ErrClosed
	}
	if wid < len(p.conns) && p.conns[wid] != nil {
		return p.conns[wid], nil
	}
	c, err := net.ListenUDP(p.network, nil)
	if err != nil {
		return nil, err
	}
	for len(p.conns) <= wid {
		p.conns = append(p.conns, nil)
	}
	p.conns[wid] = c
	return c, nil
}

func (p *udpPool) send(wid int, payload []byte) (int, error) {
	c, err := p.get(wid)
	if err != nil {
		return 0, err
	}
	return c.WriteTo(payload, p.addr)
}

func (p *udpPool) close() {
	p.mu.Lock()
	defer p.mu.Unlock()
	if p.closed {
		return
	}
	p.closed = true
	for _, c := range p.conns {
		if c != nil {
			_ = c.Close()
		}
	}
	p.conns = nil
}
