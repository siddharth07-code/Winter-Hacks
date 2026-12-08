import example.security.Signature;
import java.security.*;
import java.security.MessageDigest;
import javax.crypto.Cipher;

class JavaCrypto {
    void detect(String name) throws Exception {
        MessageDigest.getInstance("SHA-256", "SUN");
        Cipher.getInstance("AES/GCM/NoPadding");
        javax.crypto.Cipher.getInstance("DESede/CBC/PKCS5Padding");
        java.security.Signature.getInstance(/* algorithm */ "SHA256withRSA");
        KeyPairGenerator.getInstance("RSA");

        // MessageDigest.getInstance("MD5");
        String exampleCall = "Cipher.getInstance(\"DES\")";
        Signature.getInstance("SHA1withRSA");
        example.crypto.Cipher.getInstance("DES");
        MessageDigest.getInstance(name);
        MessageDigest.getInstance("SHA-" + "1");
        MessageDigest.getInstance("SHA3-256");
        Cipher.getInstance("MD5");
        java.security.Signature.getInstance("SHA256withECDSA");
        KeyPairGenerator.getInstance("EC");
    }
}
