// Package netutil holds small network helpers shared by the attack methods.
package netutil

import (
	"context"
	"crypto/rand"
	"encoding/binary"
	"math/big"
	mrand "math/rand/v2"
	"net"
	"strconv"
	"strings"
	"time"
)

const alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"

// RandString returns a random alphanumeric string of length n.
func RandString(n int) string {
	if n <= 0 {
		return ""
	}
	b := make([]byte, n)
	if _, err := rand.Read(b); err != nil {
		for i := range b {
			b[i] = alphabet[i%len(alphabet)]
		}
		return string(b)
	}
	out := make([]byte, n)
	for i, c := range b {
		out[i] = alphabet[int(c)%len(alphabet)]
	}
	return string(out)
}

// RandBytes returns n cryptographically random bytes.
func RandBytes(n int) []byte {
	if n < 0 {
		n = 0
	}
	b := make([]byte, n)
	_, _ = rand.Read(b)
	return b
}

// RandIPv4 returns a random, routable-looking IPv4 address.
func RandIPv4() [4]byte {
	var ip [4]byte
	for i := range ip {
		ip[i] = byte(mrand.IntN(254) + 1)
	}
	return ip
}

// RandPort returns a random high TCP/UDP source port.
func RandPort() uint16 {
	return uint16(1024 + mrand.IntN(65535-1024))
}

// Checksum computes the RFC 1071 internet checksum of data.
func Checksum(data []byte) uint16 {
	var sum uint32
	for i := 0; i+1 < len(data); i += 2 {
		sum += uint32(data[i])<<8 | uint32(data[i+1])
	}
	if len(data)%2 == 1 {
		sum += uint32(data[len(data)-1]) << 8
	}
	for sum>>16 != 0 {
		sum = (sum >> 16) + (sum & 0xffff)
	}
	return ^uint16(sum)
}

// BuildDNSQuery builds a raw DNS query packet (UDP payload) for name/qtype.
func BuildDNSQuery(name string, qtype uint16) []byte {
	buf := make([]byte, 12, 12+len(name)+6)
	binary.BigEndian.PutUint16(buf[0:2], uint16(mrand.IntN(65536)))
	binary.BigEndian.PutUint16(buf[2:4], 0x0100) // standard query, recursion desired
	binary.BigEndian.PutUint16(buf[4:6], 1)      // QDCOUNT
	for _, label := range strings.Split(strings.Trim(name, "."), ".") {
		if label == "" {
			continue
		}
		if len(label) > 63 {
			label = label[:63]
		}
		buf = append(buf, byte(len(label)))
		buf = append(buf, label...)
	}
	buf = append(buf, 0)
	buf = append(buf, byte(qtype>>8), byte(qtype), 0, 1) // QTYPE, QCLASS=IN
	return buf
}

// ResolveHost resolves target to a single IPv4 address when possible and
// returns the original string otherwise.
func ResolveHost(target string) string {
	if ip := net.ParseIP(target); ip != nil {
		return target
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	addrs, err := net.DefaultResolver.LookupIPAddr(ctx, target)
	if err != nil {
		return target
	}
	for _, a := range addrs {
		if v4 := a.IP.To4(); v4 != nil {
			return v4.String()
		}
	}
	if len(addrs) > 0 {
		return addrs[0].IP.String()
	}
	return target
}

// JoinHostPort joins host and port, bracketing IPv6 addresses as needed.
func JoinHostPort(host string, port int) string {
	return net.JoinHostPort(host, strconv.Itoa(port))
}

// RandBigInt returns a uniform random number in [0, max).
func RandBigInt(max int64) int64 {
	n, err := rand.Int(rand.Reader, big.NewInt(max))
	if err != nil {
		return mrand.Int64N(max)
	}
	return n.Int64()
}
