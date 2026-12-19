// Synthetic TypeScript benchmark corpus covering supported, alias, benign, ambiguous, and unsupported cases.
import * as crypto from "node:crypto";
import * as tls from "node:tls";

export function supportedTsCrypto(key: Buffer, iv: Buffer, data: Buffer): void {
  crypto.createHash("md5").update(data); // line 6: MD5
  crypto.createHash("sha-256").update(data); // line 7: SHA-256 (alias spelling)
  crypto.createCipheriv("aes-128-cbc", key, iv); // line 8: AES
  crypto.createECDH("secp384r1"); // line 9: ECDH
  tls.createServer({ minVersion: "TLSv1.2", maxVersion: "TLSv1.3" }); // line 10: TLS
}

export async function supportedWebCrypto(data: BufferSource): Promise<void> {
  await globalThis.crypto.subtle.digest("SHA-1", data); // line 14: SHA-1
  await globalThis.crypto.subtle.generateKey(
    { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" },
    false,
    ["sign", "verify"],
  ); // line 15: RSA
}

export function benignLookalikes(): string {
  // crypto.createHash("sha1")
  type HashName = "md5" | "sha256";
  const label: HashName = "md5";
  return label;
}

export async function ambiguousAndUnsupported(alg: string): Promise<void> {
  crypto.createHash(alg); // ambiguous dynamic algorithm
  await globalThis.crypto.subtle.generateKey({ name: "Ed25519" }, false, ["sign", "verify"]); // unsupported
}
