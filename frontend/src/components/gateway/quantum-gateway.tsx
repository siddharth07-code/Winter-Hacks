"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, ArrowRight, Eye, EyeOff, LockKeyhole, Mail } from "lucide-react";
import { restoreSession, useAuth } from "@/lib/auth-client";
import { Lattice } from "./lattice";
import styles from "./gateway.module.css";

const screens = {
  "sign-in": ["Welcome back.", "Sign in to your Qyphra account.", "Sign in"],
  "sign-up": ["Create an account", "Use your email to join Qyphra.", "Create an account"],
  verify: ["Verify your email", "Enter the confirmation code sent to your email.", "Verify email"],
  forgot: ["Forgot password?", "Enter your email to request a reset code.", "Send reset code"],
  reset: ["Reset password", "Enter your reset code and a new password.", "Reset password"],
};
type Screen = keyof typeof screens;

export function QuantumGateway({ destination, failed }: { destination: string; failed: boolean }) {
  const router = useRouter();
  const auth = useAuth();
  const [mode, setMode] = useState<Screen>("sign-in");
  const [email, setEmail] = useState("");
  const [visible, setVisible] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState(failed ? "Sign-in could not be completed. Please try again." : "");
  const [notice, setNotice] = useState("");
  const title = useRef<HTMLHeadingElement>(null);
  const [heading, description, action] = screens[mode];
  const code = mode === "verify" || mode === "reset";
  const password = mode !== "verify" && mode !== "forgot";
  const login = mode === "sign-in";

  useEffect(() => {
    if (auth.session) router.replace(destination);
    else if (auth.status === "idle") void restoreSession();
  }, [auth.session, auth.status, destination, router]);

  function change(next: Screen, message = "") {
    setMode(next);
    setVisible(false);
    setError("");
    setNotice(message);
    title.current?.focus();
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const form = event.currentTarget;
    const resend = (event.nativeEvent as SubmitEvent).submitter?.hasAttribute("data-resend");
    const path = resend ? (mode === "verify" ? "resend" : "forgot") : mode;
    const data = resend ? { email } : Object.fromEntries(new FormData(form));
    setPending(true);
    setNotice("");
    setError("");
    try {
      const response = await fetch("/api/auth/" + path, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data), cache: "no-store", redirect: "error", signal: AbortSignal.timeout(16000),
      });
      const result = await response.json();
      if (!response.ok) {
        setError(result.error || "Check your details and try again.");
      } else if (result.step === "complete") {
        form.reset();
        window.location.replace(destination + "?auth=complete");
      } else if (Object.hasOwn(screens, result.step)) {
        change(result.step, resend ? "Check your email for a new code." :
          result.step === "sign-in" ? "You can now sign in." : "");
      } else throw new Error();
    } catch {
      setError("Unable to connect. Please try again.");
    } finally {
      setPending(false);
    }
  }

  return (
    <section className={styles.gateway} data-quantum-gateway="" aria-label="Quantum Gateway">
      <div className={styles.art}>
        <Lattice />
        <p className={styles.brand}>Qyphra<span>.</span></p>
        <div className={styles.caption}>
          <p>Quantum Gateway</p>
          <p>The quantum era<br /><em>awaits.</em></p>
          <p>Authenticate to scan, analyze and<br />secure your codebase.</p>
        </div>
      </div>
      <div className={styles.access}>
        <Link className={styles.home} href="/"><ArrowLeft size={20} /> Return home</Link>
        <div className={styles.main}>
          <h1 ref={title} tabIndex={-1}>{heading}</h1>
          <p>{description}</p>
          <form key={mode} method="post" onSubmit={submit} aria-busy={pending}>
            <label className={styles.field}>
              <Mail /><input name="email" aria-label="Email address" placeholder="Email address" type="email"
                autoComplete="username" required maxLength={128} value={email} onChange={e => setEmail(e.target.value)} />
            </label>
            {code && <label className={styles.field}>
              <LockKeyhole /><input name="code" aria-label="Verification code" placeholder="Verification code"
                autoComplete="one-time-code" required maxLength={128} />
            </label>}
            {password && <div className={styles.field}>
              <LockKeyhole /><input name="password" type={visible ? "text" : "password"} required maxLength={256}
                aria-label={login ? "Password" : "New password"} placeholder={login ? "Password" : "New password"}
                autoComplete={login ? "current-password" : "new-password"} />
              <button type="button" aria-label={visible ? "Hide password" : "Show password"}
                onClick={() => setVisible(!visible)}>{visible ? <EyeOff /> : <Eye />}</button>
            </div>}
            {login && <button className={styles.forgot} type="button" disabled={pending}
              onClick={() => change("forgot")}>Forgot password?</button>}
            {(error || auth.status === "error") && <p role="alert">{error || "Unable to check your session. Please try again."}</p>}
            {notice && <p role="status">{notice}</p>}
            <button className={styles.primary} type="submit" disabled={pending || auth.status === "idle"}>
              {pending ? "Please wait…" : action} <ArrowRight size={22} />
            </button>
            {code && <button className={styles.forgot} type="submit" formNoValidate data-resend="" disabled={pending}>Resend code</button>}
          </form>
          <div className={styles.bottom}>
            {login && <span>New to Qyphra?</span>}
            <button type="button" disabled={pending} onClick={() => change(login ? "sign-up" : "sign-in")}>
              {login ? "Create an account" : "Back to sign in"} <ArrowRight size={22} />
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}
