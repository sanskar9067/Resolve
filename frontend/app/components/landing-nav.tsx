"use client";

import { useRef, useState } from "react";
import { Icon } from "./ui-icons";

export function LandingNav() {
  const [open, setOpen] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);

  return (
    <nav className="home-nav" aria-label="Main navigation"
      onBlur={event => {
        if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
      }}
      onKeyDown={event => {
        if (event.key === "Escape") {
          setOpen(false);
          toggle.current?.focus();
        }
      }}>
      <button ref={toggle} aria-label={open ? "Close menu" : "Open menu"}
        aria-expanded={open} aria-controls="home-links" onClick={() => setOpen(!open)}>
        {open ? <Icon name="close" size={24} /> :
          <svg width="23" height="23" viewBox="0 0 24 24" aria-hidden="true">
            <path d="M3 6h18M3 12h18M3 18h18" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
          </svg>}
      </button>
      <div id="home-links" className={open ? "expanded" : ""}>
        <a href="#how-it-works" onClick={() => setOpen(false)}>How it works</a>
        <a href="#workspace-demo" onClick={() => setOpen(false)}>Workspace demo</a>
        <a href="#faq" onClick={() => setOpen(false)}>FAQ</a>
      </div>
    </nav>
  );
}
