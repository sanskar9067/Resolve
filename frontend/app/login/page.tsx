"use client";

import Image from "next/image";
import Link from "next/link";
import { Suspense, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Field, post, Submit, SymbolIcon, values, Wordmark } from "../components/controls";
import { Icon } from "../components/ui-icons";

function Help() {
  const dialog = useRef<HTMLDialogElement>(null);
  return <>
    <button className="help" onClick={() => dialog.current?.showModal()}>
      <SymbolIcon name="help" /> Need help?
    </button>
    <dialog className="support" ref={dialog} aria-labelledby="help-title">
      <button aria-label="Close help" onClick={() => dialog.current?.close()}><Icon name="close" /></button>
      <h2 id="help-title">Account help</h2>
      <h3>Signing in for the first time?</h3>
      <p>Company owners can create an account here. If you’re joining a team, ask your owner for your work email and password.</p>
      <h3>Missing a verification code?</h3>
      <p>Check your spam folder and confirm your email address. Codes expire after five minutes. Request a new one from the verification screen.</p>
      <h3>Can’t sign in?</h3>
      <p>Check your email and password. If you’ve reached the attempt limit, wait for the time shown before trying again.</p>
    </dialog>
  </>;
}

function AccessForm() {
  const params = useSearchParams();
  const [pending, setPending] = useState<ReturnType<typeof values> | null>(null);
  const [draft, setDraft] = useState({ email: "", name: "", company_name: "" });
  const [verified, setVerified] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState(params.has("expired") ? "Your session expired. Sign in again to continue." : "");
  const [busy, setBusy] = useState(false);
  const [delay, setDelay] = useState(0);
  const form = useRef<HTMLFormElement>(null);
  const signup = params.get("mode") === "signup" && !verified;
  const login = !signup;
  const action = pending ? "verify-otp" : signup ? "signup" : "login";

  useEffect(() => {
    if (!login || verified || !form.current) return;
    try {
      const saved = localStorage.getItem("resolve-email");
      if (saved) {
        const { email, remember } = form.current.elements as HTMLFormControlsCollection & Record<string, HTMLInputElement>;
        if (!email.value) email.value = saved;
        remember.checked = true;
      }
    } catch { /* Storage is optional. */ }
  }, [login, verified]);

  useEffect(() => {
    if (!delay) return;
    const id = setTimeout(() => setDelay(delay - 1), 1000);
    return () => clearTimeout(id);
  }, [delay]);

  async function send(resend = false) {
    if (!form.current || busy) return;
    const fields = new FormData(form.current);
    const details = pending || values(form.current);
    setBusy(true);
    setError("");
    setNotice("");
    try {
      if (resend || action === "signup") {
        await post("signup", details);
        setPending(details);
        setDelay(30);
        if (resend) {
          form.current?.reset();
          setNotice("A new code is on its way.");
        }
      } else if (action === "verify-otp") {
        await post(action, { ...details, otp: Number(fields.get("otp")) });
        setVerified(details.email);
        window.history.replaceState(null, "", "/login");
        setPending(null);
        setNotice("Email verified. Sign in to your new workspace.");

      } else {
        await post("login", { email: details.email, password: details.password });
        try {
          if (fields.has("remember")) localStorage.setItem("resolve-email", details.email);
          else localStorage.removeItem("resolve-email");
        } catch { /* Sign-in also works with storage disabled. */ }
        window.location.replace("/workspace");
        return;
      }
    } catch (err) {
      setError((err as Error).message);
    }
    setBusy(false);
  }

  return <section className="account">
    <h1>{pending ? "Check your inbox" : signup ? "Create account" : "Welcome back"}</h1>
    <p className="intro">{pending ? <>Enter the six-digit code sent to <strong>{pending.email}</strong>. It expires in 5 minutes.</>
      : signup ? "Set up a Resolve workspace for your company." : "Sign in to your Resolve workspace."}</p>
    {error && <div role="alert" className="message problem">{error}</div>}
    {notice && <div role="status" className="message">{notice}</div>}
    <form ref={form} key={action} onSubmit={e => { e.preventDefault(); send(); }}>
      {pending ? <div className="entry">
        <label htmlFor="otp">Verification code</label>
        <div className="input-shell"><input id="otp" name="otp" autoFocus required autoComplete="one-time-code" inputMode="numeric"
          pattern="[0-9]{6}" maxLength={6} placeholder="000000" /></div>
      </div> : <>
        {signup && <Field name="name" initial={draft.name} />}
        <Field name="email" initial={verified || draft.email} />
        {signup && <Field name="company_name" initial={draft.company_name} />}
        <Field name="password" login={login} />
        {login && <label className="remember"><input name="remember" type="checkbox" />Remember my email</label>}
      </>}
      <Submit busy={busy}>{pending ? "Verify email" : signup ? "Create account" : "Sign in"}</Submit>
    </form>
    {pending ? <div className="change-mode">
      <button disabled={busy || !!delay} onClick={() => send(true)}>Resend code{delay ? " in " + delay + "s" : ""}</button>
      <button disabled={busy} onClick={() => {setDraft({ email: pending.email, name: pending.name, company_name: pending.company_name }); setPending(null); setError(""); setNotice("");}}>Edit details</button>
    </div> : <div className="change-mode">
      {login ? "Don’t have an account?" : "Already have an account?"}
      <a href={login ? "/login?mode=signup" : "/login"}>{login ? "Create account" : "Sign in"}</a>
    </div>}
    {login && <>
      <div className="divider">or</div>
      <Link className="secondary" prefetch={false} href="/demo"><SymbolIcon name="compass" /> Explore demo workspace</Link>
    </>}
  </section>;
}

export default function Login() {
  return <main className="resolve access">
    <aside className="scene">
      <Image src="/valley.png" alt="" fill preload sizes="(max-width: 760px) 100vw, 50vw" />
      <Link href="/" aria-label="Resolve home"><Wordmark /></Link>
      <p>Go further,<br /><em>together.</em></p>
    </aside>
    <div className="access-side">
      <Help />
      <Suspense fallback={<p>Loading…</p>}><AccessForm /></Suspense>
    </div>
  </main>;
}
