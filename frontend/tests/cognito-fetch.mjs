// Loaded only by the Playwright Next.js process. Never forward a fixture to AWS.
const actualFetch = globalThis.fetch;
globalThis.fetch = (input, init) => {
  const url = new URL(input instanceof Request ? input.url : input);
  const directory = "http://127.0.0.1:8300/test-auth";
  if (url.href === "https://cognito-idp.us-east-1.amazonaws.com/") {
    return actualFetch(directory + "/direct", init);
  }
  if (url.href === "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_TestPool/.well-known/jwks.json") {
    return actualFetch(directory + "/jwks", init);
  }
  if (url.hostname.endsWith(".amazonaws.com")) throw new Error("Unexpected AWS request");
  return actualFetch(input, init);
};
