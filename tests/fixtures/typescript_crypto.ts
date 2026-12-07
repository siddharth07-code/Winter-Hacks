import { createCipheriv, createHash, generateKeyPairSync } from "node:crypto";

const weakHash = createHash("sha1").update("legacy").digest("hex");
const strongHash = createHash("sha-256").update("modern").digest("hex");
const cipher = createCipheriv("aes-256-gcm", key, iv);
const pair = generateKeyPairSync("rsa", { modulusLength: 2048 });

const example = 'createHash("md5") is documentation, not a call';
