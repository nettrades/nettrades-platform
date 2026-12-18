package coordlink

import (
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"strings"
	"time"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/gpu"
)

// verifyForTest checks a heartbeat token the way the Coordinator does
// (src/core/node_enrolment.py verify_heartbeat), without the replay cache.
func verifyForTest(tok string, body []byte, pub ed25519.PublicKey, nodeKey string) error {
	parts := strings.Split(tok, ".")
	if len(parts) != 3 {
		return errors.New("malformed token")
	}
	sig, err := base64.RawURLEncoding.DecodeString(parts[2])
	if err != nil || !ed25519.Verify(pub, []byte(parts[0]+"."+parts[1]), sig) {
		return errors.New("bad signature")
	}
	raw, _ := base64.RawURLEncoding.DecodeString(parts[1])
	var c struct {
		Iss string `json:"iss"`
		Aud string `json:"aud"`
		Iat int64  `json:"iat"`
		Exp int64  `json:"exp"`
		Jti string `json:"jti"`
		Bh  string `json:"bh"`
	}
	if err := json.Unmarshal(raw, &c); err != nil {
		return err
	}
	sum := sha256.Sum256(body)
	now := time.Now().Unix()
	switch {
	case c.Aud != "nettrades-coordinator":
		return errors.New("wrong audience")
	case c.Iss != nodeKey:
		return errors.New("wrong issuer")
	case c.Exp-c.Iat > 60 || c.Exp <= c.Iat:
		return errors.New("token lifetime too long")
	case c.Iat > now+30 || now > c.Exp+30:
		return errors.New("token time out of range")
	case c.Jti == "":
		return errors.New("missing jti")
	case c.Bh != base64.RawURLEncoding.EncodeToString(sum[:]):
		return errors.New("body does not match the token")
	}
	return nil
}

func gpuResultForTest() gpu.Result {
	return gpu.Result{GPUs: []gpu.Info{
		{Vendor: "nvidia", Index: 0, VRAMTotalMiB: 24576, UtilPercent: 50, TempC: 70},
		{Vendor: "nvidia", Index: 1, VRAMTotalMiB: 8192, UtilPercent: -1, TempC: -1},
	}}
}
