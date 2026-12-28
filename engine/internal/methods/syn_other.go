//go:build !linux

package methods

import (
	"errors"
	"runtime"

	"dengine/internal/engine"
)

func init() {
	engine.Register("syn", true, func() engine.Attacker { return &SYNFlood{} })
}

// SYNFlood is only implemented on Linux.
type SYNFlood struct{}

func (s *SYNFlood) Setup(*engine.Config) error {
	return errors.New("the syn method is only supported on Linux (raw sockets); use udp or http instead")
}

func (s *SYNFlood) Strike(int) (int, error) {
	return 0, errors.New("syn is not supported on " + runtime.GOOS)
}

func (s *SYNFlood) Close() {}
