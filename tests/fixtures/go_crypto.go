package sample

import "crypto/md5"
import (
    "crypto/aes"
    "crypto/des"
    legacy "crypto/sha1"
    digest "crypto/sha256"
    rsa `crypto/rsa`
    custom "example.org/crypto/md5"
)

func detect(data []byte) {
    _ = md5.Sum(data)
    _ = legacy.New()
    _ = digest.Sum256(data)
    _ = digest.New224()
    _, _ = aes.NewCipher(data)
    _, _ = des.NewCipher(data)
    _, _ = des.NewTripleDESCipher(data)
    _, _ = rsa.GenerateKey(nil, 2048)
    _, _ = rsa.SignPSS(nil, nil, 0, data, nil)
    _ = rsa.VerifyPSS(nil, 0, data, nil, nil)
    _, _ = rsa.EncryptPKCS1v15(nil, nil, data)
    _, _ = rsa.DecryptPKCS1v15(nil, nil, data)

    // md5.New()
    _ = "digest.Sum256(data)"
    _ = custom.Sum(data)
    _ = wrapper.md5.Sum(data)
    _ = sha1.New()
    _ = rsa.PSSSaltLengthAuto
}
