// Synthetic Java benchmark corpus covering supported, alias, benign, ambiguous, and unsupported cases.
import java.security.KeyPairGenerator;
import java.security.MessageDigest;
import java.security.Signature;
import javax.crypto.Cipher;
import javax.crypto.KeyAgreement;
import javax.crypto.SecretKeyFactory;
import javax.net.ssl.SSLContext;

public class JavaCases {
  public void supportedJavaCrypto(String dynamicAlg) throws Exception {
    MessageDigest.getInstance("MD5"); // line 12: MD5
    MessageDigest.getInstance("SHA-1"); // line 13: SHA-1
    MessageDigest.getInstance("SHA-256"); // line 14: SHA-256
    MessageDigest.getInstance("SHA1"); // line 15: SHA-1 (alias)
    Cipher.getInstance("DES/ECB/PKCS5Padding"); // line 16: DES
    Cipher.getInstance("DESede/CBC/PKCS5Padding"); // line 17: 3DES
    Cipher.getInstance("AES/GCM/NoPadding"); // line 18: AES
    KeyPairGenerator.getInstance("RSA"); // line 19: RSA
    KeyPairGenerator.getInstance("EC"); // line 20: EC
    Signature.getInstance("SHA256withECDSA"); // line 21: ECDSA
    KeyAgreement.getInstance("ECDH"); // line 22: ECDH
    SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256"); // line 23: PBKDF2
    SSLContext.getInstance("TLSv1.2"); // line 24: TLS
    SSLContext.getInstance("TLSv1.3"); // line 25: TLS
    // Benign lookalikes:
    // MessageDigest.getInstance("MD5");
    String doc = "Cipher.getInstance(\"DES/ECB/PKCS5Padding\")";
    CustomDigest.getInstance("MD5");
    // Ambiguous and unsupported:
    MessageDigest.getInstance(dynamicAlg); // ambiguous dynamic algorithm
    KeyPairGenerator.getInstance("Ed25519"); // unsupported by current rules
    assert doc != null;
  }

  static class CustomDigest {
    static Object getInstance(String alg) { return alg; }
  }
}
