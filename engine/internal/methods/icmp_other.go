//go:build !linux

package methods

import (
	"errors"
	"runtime"

	"dengine/internal/engine"
)

func init() {
	engine.Register("icmp", true, func() engine.Attacker { return &ICMPFlood{} })
}

// ICMPFlood is only implemented on Linux.
type ICMPFlood struct{}

func (i *ICMPFlood) Setup(*engine.Config) error {
	return errors.New("the icmp method is only supported on Linux (raw sockets); use udp or http instead")
}

func (i *ICMPFlood) Strike(int) (int, error) {
	return 0, errors.New("icmp is not supported on " + runtime.GOOS)
}

func (i *ICMPFlood) Close() {}
