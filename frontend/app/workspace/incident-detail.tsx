import Link from "next/link";
import { useEffect, useState } from "react";
import { Icon } from "../components/ui-icons";
import type { Call, State, Ticket } from "./live";
import "./incident.css";

type Props = { state: State; call: Call; online: boolean; ticket: Ticket };
type Note = { id: number; body: string; author_id: number; created_at: string };
type Page = { notes: Note[]; more: boolean };
const timestamp = (value: string) =>
  new Date(value).toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });

function WorkNotes({ ticket, state, call, online }: Props) {
  const [page, setPage] = useState<Page>();
  const [error, fail] = useState("");
  const [draft, write] = useState("");
  const [saving, save] = useState(false);
  const [older, loadingOlder] = useState(false);
  const [retry, refresh] = useState(0);
  const number = ticket.number;
  useEffect(() => {
    if (!online) return;
    let active = true;
    call<Page>("incident.notes", { number })
      .then((latest) => {
        if (!active) return;
        setPage((old) => {
          if (
            !old ||
            !latest.more ||
            !old.notes.some((n) => n.id === latest.notes.at(-1)?.id)
          )
            return latest;
          return {
            notes: [
              ...latest.notes,
              ...old.notes.filter((n) => n.id < latest.notes.at(-1)!.id),
            ],
            more: old.more,
          };
        });
      })
      .catch((e) => {
        if (active) fail(e.message);
      });
    return () => {
      active = false;
    };
  }, [call, number, ticket.updated_at, online, retry]);

  async function loadOlder() {
    const before = page?.notes.at(-1)?.id;
    if (!before || older) return;
    loadingOlder(true);
    fail("");
    try {
      const next = await call<Page>("incident.notes", { number, before });
      setPage((old) =>
        old && old.notes.at(-1)?.id === before
          ? { notes: [...old.notes, ...next.notes], more: next.more }
          : old,
      );
    } catch (e) {
      fail((e as Error).message);
    } finally {
      loadingOlder(false);
    }
  }
  async function post() {
    if (!draft.trim() || saving || !online) return;
    save(true);
    fail("");
    try {
      await call("incident.note", { number, body: draft.trim() });
      write("");
    } catch (e) {
      fail((e as Error).message);
    } finally {
      save(false);
    }
  }
  return (
    <section className="incident-card work-notes">
      <h2>Work notes</h2>
      <p>Share progress with everyone at {state.me.company_name}.</p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void post();
        }}
      >
        <textarea
          aria-label="Work note"
          placeholder="What did you check, change or discover?"
          rows={4}
          maxLength={4000}
          value={draft}
          disabled={saving}
          onChange={(e) => write(e.target.value)}
        />
        <div className="note-controls">
          <small>{draft.length.toLocaleString()} / 4,000</small>
          <button
            className="action"
            disabled={!online || saving || !draft.trim()}
          >
            {saving ? "Posting…" : "Add note"}
          </button>
        </div>
      </form>
      {error && (
        <div role="alert">
          {error}{" "}
          <button
            onClick={() => {
              fail("");
              refresh((n) => n + 1);
            }}
          >
            Reload notes
          </button>
        </div>
      )}
      <div aria-live="polite">
        {!page && !error && <p>Loading notes…</p>}
        {page && !page.notes.length && (
          <p className="notes-empty">No work notes yet.</p>
        )}
        {page?.notes.map((note) => {
          const name =
            state.people.find((p) => p.id === note.author_id)?.name ||
            "Team member";
          return (
            <article key={note.id}>
              <span className="note-avatar" aria-hidden="true">
                {name
                  .split(/\s+/)
                  .slice(0, 2)
                  .map((n) => n[0])
                  .join("")
                  .toUpperCase()}
              </span>
              <div>
                <strong>{name}</strong>
                <time dateTime={note.created_at}>
                  {timestamp(note.created_at)}
                </time>
                <p>{note.body}</p>
              </div>
            </article>
          );
        })}
      </div>
      {page?.more && (
        <button
          className="note-older"
          disabled={older || !online}
          onClick={loadOlder}
        >
          {older ? "Loading…" : "Show older notes"}
        </button>
      )}
    </section>
  );
}

function Assignment({ ticket, state, call, online }: Props) {
  const team = state.teams.find((t) => t.id === ticket.team_id);
  const me = state.me;
  const manage = me.role === "Owner" || team?.manager_id === me.id;
  const member = team?.member_ids.includes(me.id);
  const canAssign = manage || member;
  const canUpdate = manage || (member && ticket.assignee_id === me.id);
  const [assignee, assign] = useState(String(ticket.assignee_id ?? ""));
  const [status, change] = useState(ticket.status);
  const [busy, save] = useState(false);
  const [error, fail] = useState("");
  const changed =
    String(ticket.assignee_id ?? "") !== assignee || ticket.status !== status;
  async function submit() {
    if (!changed || busy || !canAssign) return;
    save(true);
    fail("");
    try {
      await call("incident.update", {
        id: ticket.id,
        version: ticket.version,
        assignee_id: assignee ? Number(assignee) : null,
        status: canUpdate ? status : ticket.status,
      });
    } catch (e) {
      fail((e as Error).message);
    } finally {
      save(false);
    }
  }
  return (
    <form
      className="incident-card ticket-settings"
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      <h2>Incident details</h2>
      <div>
        <small>Receiving team</small>
        <strong>{team?.name}</strong>
      </div>
      <div>
        <small>Reported by</small>
        <strong>
          {state.people.find((p) => p.id === ticket.reporter_id)?.name}
        </strong>
      </div>
      <div>
        <small>Opened</small>
        <time dateTime={ticket.created_at}>{timestamp(ticket.created_at)}</time>
      </div>
      <div>
        <label>
          Assigned to
          <select
            name="assignee_id"
            value={assignee}
            disabled={busy || !canAssign}
            onChange={(e) => assign(e.target.value)}
          >
            <option value="">Unassigned</option>
            {state.people
              .filter((p) => team?.member_ids.includes(p.id))
              .map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                  {p.id === me.id ? " (you)" : ""} · {p.email}
                </option>
              ))}
          </select>
        </label>
        {member && assignee !== String(me.id) && (
          <button
            disabled={busy}
            type="button"
            onClick={() => assign(String(me.id))}
          >
            Assign to me
          </button>
        )}
      </div>
      <label>
        Status
        <select
          name="status"
          value={status}
          disabled={busy || !canUpdate}
          onChange={(e) => change(e.target.value)}
        >
          <option>Open</option>
          <option>In progress</option>
          <option>Resolved</option>
        </select>
      </label>
      {error && <div role="alert">{error}</div>}
      {canAssign ? (
        <button className="action" disabled={!changed || busy || !online}>
          {busy ? "Saving…" : "Save changes"}
        </button>
      ) : (
        <p>
          Only the receiving team and owner can assign this ticket. You can
          still add work notes.
        </p>
      )}
    </form>
  );
}

export default function IncidentDetail({
  ticket,
  investigate,
  ...props
}: Omit<Props, "ticket"> & { ticket?: Ticket; investigate: () => void }) {
  return (
    <main className="incident-detail">
      <Link className="ticket-back" href="/workspace">
        <Icon name="arrow" size={17} style={{ transform: "rotate(180deg)" }} />{" "}
        All incidents
      </Link>
      {!ticket ? (
        <section className="incident-card">
          <h1>Incident unavailable</h1>
          <p>Check the number or return to your company’s incident list.</p>
        </section>
      ) : (
        <>
          <header className="title">
            <div>
              <div className="ticket-tags">
                <strong>Incident #{ticket.number}</strong>
                <b className={ticket.priority}>{ticket.priority}</b>
                <em data-status={ticket.status}>{ticket.status}</em>
              </div>
              <h1>{ticket.title}</h1>
            </div>
            <button className="action" onClick={investigate}>
              <Icon name="spark" size={17} />
              Investigate with AI
            </button>
          </header>
          <div className="incident-grid">
            <section className="incident-card ticket-description">
              <h2>Description</h2>
              <p>{ticket.description || "No description provided."}</p>
            </section>
            <Assignment key={ticket.version} ticket={ticket} {...props} />
            <WorkNotes ticket={ticket} {...props} />
          </div>
        </>
      )}
    </main>
  );
}
