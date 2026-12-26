import Image from "next/image";
import Link from "next/link";
import { cookies } from "next/headers";
import { Wordmark } from "./components/controls";
import { Icon } from "./components/ui-icons";
import { LandingNav } from "./components/landing-nav";
import "./landing.css";

const steps = [
  ["grid", "Create your workspace", "Register with your name, company, and work email. You’ll be the workspace owner."],
  ["mail", "Verify your email", "Enter the six-digit code from your inbox, then sign in to your new account."],
  ["users", "Add your team", "Create an account for each teammate, choose their role, and share their sign-in details privately."],
];

const questions = [
  ["How do I join an existing team?", "Ask your company owner to add you. Once they’ve shared your account details, sign in with your work email and password."],
  ["Who can add people to a workspace?", "The owner who registered the company can add people and assign each person the Manager or Team Member role."],
  ["What if my verification code expires?", "Codes expire after five minutes. Select Resend code on the verification screen and enter the newest code from your inbox."],
  ["Will the demo affect my workspace?", "No. The demo uses sample incidents, and edits stay in this browser. Your company accounts are separate."],
];

export default async function Home() {
  const signedIn = (await cookies()).has("access_token");
  const destination = signedIn ? "/workspace" : "/login?mode=signup";

  return (
    <div className="resolve landing-page" id="top">
      <main>
        <section className="summit" aria-labelledby="headline">
          <Image className="summit-art" src="/summit.png" alt="" fill sizes="(max-width: 1150px) 1160px, 110vw" preload />
          <header className="home-header">
            <a className="home-logo" href="#top" aria-label="Resolve home"><Wordmark /></a>
            <LandingNav />
            <div className="home-account">
              {!signedIn && <Link href="/login">Sign in</Link>}
              <Link className="nav-cta" href={destination}>
                {signedIn ? "Workspace" : "Get started"} <Icon name="arrow" size={17} />
              </Link>
            </div>
          </header>
          <div className="summit-copy">
            <h1 id="headline">Go further, <em>together.</em></h1>
            <p>Report incidents across teams, assign tickets and chat with the people who can help.</p>
            <div className="home-actions">
              <Link className="main-cta" href={destination}>
                {signedIn ? "Open workspace" : "Create workspace"} <Icon name="arrow" size={19} />
              </Link>
              <Link className="try-demo" href="/demo" prefetch={false}>
                <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true">
                  <circle cx="10" cy="10" r="8.5" fill="none" stroke="currentColor" strokeWidth="1.5" />
                  <path d="M8 6.7v6.6l5.4-3.3z" fill="currentColor" />
                </svg>
                Explore demo
              </Link>
            </div>
          </div>
          <a href="#how-it-works" aria-label="Scroll to how it works" className="down"><Icon name="arrow" size={21} /></a>
        </section>

        <section className="home-section setup" id="how-it-works">
          <span className="kicker">How it works</span>
          <h2>From signup to your first teammate.</h2>
          <ol>
            {steps.map(([icon, title, copy]) => (
              <li key={title}>
                <span className="step-icon"><Icon name={icon} size={25} /></span>
                <h3>{title}</h3>
                <p>{copy}</p>
              </li>
            ))}
          </ol>
        </section>

        <section className="sample-section" id="workspace-demo">
          <div className="home-section sample-inner">
            <div>
              <span className="kicker">Workspace demo</span>
              <h2>Take the demo for a spin.</h2>
              <p>Explore a sample service desk. Open an incident, check its priority, or mark it resolved. You can try it without an account.</p>
              <Link className="main-cta" prefetch={false} href="/demo">Open demo <Icon name="arrow" size={18} /></Link>
            </div>
            <div className="queue-preview">
              <h3>Incident queue <span>Sample data</span></h3>
              {[
                ["INC-1042", "Elevated response times on authentication API", "In progress"],
                ["INC-1041", "Unable to access the analytics dashboard", "Open"],
                ["INC-1037", "Search indexing delay after deployment", "Resolved"],
              ].map(([id, title, status]) => (
                <div key={id}><small>{id}</small><strong>{title}</strong><span>{status}</span></div>
              ))}
            </div>
          </div>
        </section>

        <section className="home-section faq-section" id="faq">
          <div><span className="kicker">FAQ</span><h2>Common questions</h2></div>
          <div>
            {questions.map(([question, answer]) => (
              <details key={question}>
                <summary>{question}<Icon name="plus" size={22} /></summary>
                <p>{answer}</p>
              </details>
            ))}
          </div>
        </section>
      </main>
      <footer className="home-section home-footer">
        <a href="#top" aria-label="Resolve home"><Wordmark /></a>
        <Link href={signedIn ? "/workspace" : "/login"}>{signedIn ? "Workspace" : "Sign in"}</Link>
        <a href="#top">Back to top <Icon name="arrow" size={17} /></a>
      </footer>
    </div>
  );
}
