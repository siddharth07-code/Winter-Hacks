// Synthetic JavaScript benchmark corpus covering supported, alias, benign, ambiguous, and unsupported cases.
const crypto = require("crypto");
const c = require("node:crypto");
const tls = require("tls");

function supportedNodeCrypto(key, iv, data) {
  crypto.createHash("md5").update(data); // line 7: MD5
  crypto.createHash("sha1").update(data); // line 8: SHA-1
  crypto.createHash("sha256").update(data); // line 9: SHA-256
  c.createHmac("sha256", key).update(data); // line 10: SHA-256 (aliased require)
  crypto.createCipheriv("aes-256-gcm", key, iv); // line 11: AES
  crypto.createCipheriv("des-ecb", key, null); // line 12: DES
  crypto.generateKeyPairSync("rsa", { modulusLength: 2048 }); // line 13: RSA
  crypto.generateKeyPairSync("ec", { namedCurve: "prime256v1" }); // line 14: EC
  crypto.createECDH("prime256v1"); // line 15: ECDH
  tls.createSecureContext({ minVersion: "TLSv1.1", maxVersion: "TLSv1.2" }); // line 16: TLS (min + max)
}

function benignLookalikes() {
  // crypto.createHash("md5")
  const note = "createCipheriv('des-ecb') is documented here";
  const helper = { createHash: (name) => name };
  helper.createHash("md5");
  return note;
}

function ambiguousAndUnsupported(algName) {
  crypto.createHash(algName); // ambiguous dynamic algorithm
  crypto.generateKeyPairSync("ed25519"); // unsupported by current rules
}

module.exports = { supportedNodeCrypto, benignLookalikes, ambiguousAndUnsupported };
