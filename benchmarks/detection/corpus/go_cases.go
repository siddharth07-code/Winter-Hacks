// Synthetic Go benchmark corpus covering supported, alias, benign, ambiguous, and unsupported cases.
package cases

import (
	"crypto/aes"
	"crypto/des"
	"crypto/dsa"
	"crypto/ecdh"
	"crypto/ecdsa"
	"crypto/ed25519"
	"crypto/md5"
	hmd5 "crypto/md5"
	"crypto/rsa"
	"crypto/sha1"
	"crypto/sha256"
	"crypto/tls"
)

func SupportedGoCrypto(key []byte) {
	_ = md5.New()                                    // line 20: MD5
	_ = hmd5.New()                                   // line 21: MD5 (aliased import)
	_ = sha1.New()                                   // line 22: SHA-1
	_ = sha256.New()                                 // line 23: SHA-256
	_, _ = aes.NewCipher(key)                        // line 24: AES
	_, _ = des.NewCipher(key)                        // line 25: DES
	_, _ = des.NewTripleDESCipher(key)               // line 26: 3DES
	_, _ = rsa.GenerateKey(nil, 2048)                // line 27: RSA
	_, _ = ecdsa.GenerateKey(nil, nil)               // line 28: ECDSA
	_ = ecdh.P256()                                  // line 29: ECDH
	_ = dsa.GenerateParameters(nil, nil, dsa.L2048N256) // line 30: DSA
	_ = &tls.Config{MinVersion: tls.VersionTLS10, MaxVersion: tls.VersionTLS12} // line 31: TLS
	_ = &tls.Config{MinVersion: tls.VersionTLS13}    // line 32: TLS
}

func BenignAndUnsupported() {
	// _ = md5.New()
	note := "crypto/des is deprecated"
	_, _, _ = ed25519.GenerateKey(nil) // unsupported by current rules
	_ = note
}
