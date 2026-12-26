import dynamic from "next/dynamic";
import { useEffect, useRef, useState } from "react";
import type { State } from "./live";
import { Icon } from "../components/ui-icons";
import "./assistant.css";

const SourceEditor = dynamic(() => import("./source-editor"), { ssr: false });

type Mode = "analysis" | "code" | "clarify";
type Room = { kind: string; target: number };
type Proposal = { kind: "diff" | "snippet"; path: string; text: string; start?: number };
type Turn = {
  question: string;
  cached?: boolean;
  mode: Mode;
  messages: number;
  plan?: string[];
  attachments?: string[];
  decision: string;
  proposal: Proposal | null;
  findings: { explanation: string; evidence: string; verification: string };
  sources: Array<{ path: string; start: number; end: number; text: string }>;
};
type Task = {
  id: number | null;
  title: string;
  revision: number;
  project: string;
  sha: string;
  files: Record<string, string>;
  drafts: Record<string, string>;
  patches: Record<string, string>;
  turns: Turn[];
  incident_id: number | null;
  room: Room | null;
  model: string;
  limited: boolean;
};
type Recent = { id: number; title: string };
type Props = { state: State; incident?: number; back: () => void };
type View = "source" | "proposal" | "changes";

async function api<T>(repo_id: number, action: string, params: object = {}): Promise<T> {
  const res = await fetch("/api/assistant?studio=1", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ repo_id, action, ...params }),
  });
  const json = await res.json();
  if (!res.ok)
    throw Error(typeof json.detail === "string" ? json.detail : "Check your task settings and retry.");
  return json;
}
function download(name: string, text: string) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
function Glyph({ name }: { name: string }) {
  return <Icon name={name} size={16} />;
}
export default function Assistant(props: Props) {
  const repos = props.state.repos.filter((r) =>
    /^https:\/\/(www\.)?github\.com\/[^/]+\/[^/]+\/?$/i.test(r.url),
  );
  const [chosen, pick] = useState(repos[0]?.id);
  const repo = repos.find((r) => r.id === chosen) || repos[0];
  if (!repo)
    return (
      <div className="resolve studio-empty">
        <button onClick={props.back}>← Workspace</button>
        <p>Link a public GitHub repository under Repositories to start a coding task.</p>
      </div>
    );
  return <Desk key={repo.id} {...props} repos={repos} repo={repo.id} pick={pick} />;
}

function Desk({
  state,
  repo,
  repos,
  pick,
  incident,
  back,
}: Props & { repo: number; repos: State["repos"]; pick: (id: number) => void }) {
  const [task, setTask] = useState<Task>();
  const [recent, setRecent] = useState<Recent[]>([]);
  const [ticket, setTicket] = useState(String(incident ?? ""));
  const [room, setRoom] = useState("");
  const [path, setPath] = useState("");
  const [attachments, attach] = useState<string[]>([]);
  const addFile = (file: string) => attach(old => old.includes(file) ? old : [...old,file].slice(0,4));
  const [view, setView] = useState<View>("source");
  const [panel, show] = useState("chat");
  const [review, selectReview] = useState<number>(-1);
  const [editing, edit] = useState<string | null>(null);
  const [prompt, write] = useState("");
  const [stage, setStage] = useState("Loading repository");
  const [run, setRun] = useState("");
  const [error, fail] = useState("");
  const [query, filter] = useState("");
  const [line, highlight] = useState(0);
  const log = useRef<HTMLDivElement>(null),
    input = useRef<HTMLTextAreaElement>(null);
  const busy = !!stage,
    last = task?.turns.at(-1),
    pending = last?.decision === "pending";
  const proposal = task?.turns[review]?.proposal;
  const changes = Object.entries(task?.patches || {});
  const content = task?.drafts[path] ?? task?.files[path] ?? "";
  const files = Object.keys(task?.files || {});
  const patch = changes.map(([, text]) => text).join("");
  function install(t: Task, initial = false) {
    setTask(t);
    setTicket(String(t.incident_id ?? (initial ? (incident ?? "") : "")));
    setRoom(t.room ? t.room.kind + ":" + t.room.target : "");
    setPath(
      Object.keys(t.drafts)[0] ||
        Object.keys(t.files).find((k) => k.toLowerCase() === "readme.md") ||
        Object.keys(t.files)[0] ||
        "",
    );
    attach([]);
    filter("");
    write("");
    edit(null);
    highlight(0);
    show("chat");
    selectReview(t.turns.length - 1);
    setView(t.turns.at(-1)?.decision === "pending" ? "proposal" : "source");
  }
  useEffect(() => {
    let active = true;
    Promise.all([api<Task>(repo, "open"), api<{ tasks: Recent[] }>(repo, "list")])
      .then(([t, list]) => {
        if (active) {
          install(t, true);
          setRecent(list.tasks);
        }
      })
      .catch((e) => {
        if (active) fail(e.message);
      })
      .finally(() => {
        if (active) setStage("");
      });
    return () => {
      active = false;
    };
    // Each repository owns a fresh Desk and consumes the incident only on first load.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [repo]);
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [task, stage]);
  useEffect(() => {
    if (!run) return;
    let active = true;
    const progress = (event: Event) => {
      const update = (event as CustomEvent<{ run: string; stage: string }>).detail;
      if (update.run === run) setStage(update.stage);
    };
    window.addEventListener("resolve-ai-progress", progress);
    const timer = setInterval(() => {
      void api<{ stage: string }>(repo, "progress", { run })
        .then((r) => {
          if (active && r.stage) setStage(r.stage);
        })
        .catch(() => {});
    }, 5000);
    return () => {
      active = false;
      window.removeEventListener("resolve-ai-progress", progress);
      clearInterval(timer);
    };
  }, [run, repo]);
  const canLeave = () => editing === null || editing === content || confirm("Discard unsaved edits?");
  function openFile(file: string, n = 0) {
    if (!canLeave()) return;
    edit(null);
    setView("source");
    setPath(file);
    highlight(n);
    show("review");
  }
  function inspect(index: number) {
    if (!canLeave()) return;
    edit(null);
    selectReview(index);
    setView("proposal");
    show("review");
  }
  async function load(id?: number, confirmed = false) {
    if (busy || (!confirmed && !canLeave())) return;
    fail("");
    setStage("Opening task");
    try {
      install(await api<Task>(repo, "open", { task: id }));
      setRecent((await api<{ tasks: Recent[] }>(repo, "list")).tasks);
    } catch (e) {
      fail((e as Error).message);
    } finally {
      setStage("");
    }
  }
  async function action(name: string, text = "") {
    if (!task || busy) return;
    const [kind, target] = room.split(":");
    const key = Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-");
    if (name === "run") setRun(key);
    setStage(name === "run" ? "Reading context" : "Saving");
    fail("");
    try {
      const response = await api<Task>(repo, name, {
        task: task.id,
        revision: task.revision,
        sha: task.sha,
        text,
        ...(name === "run" ? { attachments } : { path }),
        incident_id: ticket ? Number(ticket) : null,
        room: target ? { kind, target: Number(target) } : null,
        run: key,
      });
      const updated = { ...response, files: task.files };
      setTask(updated);
      edit(null);
      setRecent((old) => [
        { id: updated.id!, title: updated.title },
        ...old.filter((r) => r.id !== updated.id),
      ]);
      const turn = updated.turns.at(-1);
      if (name === "run") {
        write("");
        attach([]);
        selectReview(updated.turns.length - 1);
        if (turn?.proposal) {
          setView("proposal");
          show("review");
        }
      } else if (name === "accept") {
        setView("changes");
        setPath(turn!.proposal!.path);
      } else if (name === "reject") setView("source");
      else if (name === "save") {
        setView("source");
      }
    } catch (e) {
      fail((e as Error).message);
    } finally {
      setRun("");
      setStage("");
    }
  }
  async function remove() {
    if (
      !task?.id ||
      !canLeave() ||
      !confirm("Delete this private task, its conversation and all draft changes?")
    )
      return;
    try {
      await api(repo, "delete", { task: task.id, revision: task.revision });
      edit(null);
      await load(undefined, true);
    } catch (e) {
      fail((e as Error).message);
    }
  }
  const send = () => {
    if (!busy && !pending && editing === null && (prompt.trim() || room || ticket || attachments.length))
      void action("run", prompt);
  };
  const [statPlus, statMinus] = ["+", "-"].map(
    (sign) =>
      patch.split("\n").filter((l) => l.startsWith(sign) && !l.startsWith(sign.repeat(3))).length,
  );
  return (
    <div className="resolve studio" data-panel={panel}>
      <header className="st-top">
        <button
          disabled={busy}
          onClick={() => {
            if (canLeave()) back();
          }}
        >
          <Glyph name="arrow" /> Resolve
        </button>
        <span className="st-slash">/</span>
        <strong>Code workspace</strong>
        <div className="st-mobile">
          {["files", "chat", "review"].map((p) => (
            <button key={p} aria-pressed={p === panel} onClick={() => show(p)}>
              {p}
            </button>
          ))}
        </div>
        <small>
          <i />
          Anthropic Claude
        </small>
        <span className="st-person">{state.me.name}</span>
      </header>
      <aside className="st-sidebar">
        <div className="st-project">
          <Glyph name="git" />
          <select
            aria-label="Repository"
            value={repo}
            disabled={busy}
            onChange={(e) => {
              if (canLeave()) pick(Number(e.target.value));
            }}
          >
            {repos.map((r) => (
              <option key={r.id} value={r.id}>
                {r.name}
              </option>
            ))}
          </select>
        </div>
        <button className="st-new" disabled={busy} onClick={() => load()}>
          <Glyph name="plus" />
          New task
        </button>
        <h4>Recent tasks</h4>
        <div className="st-recent">
          {recent.map((t) => (
            <button
              title={t.title}
              key={t.id}
              aria-current={task?.id === t.id ? "page" : undefined}
              disabled={busy}
              onClick={() => load(t.id)}
            >
              <Glyph name="mail" />
              <span>{t.title}</span>
            </button>
          ))}
          {!recent.length && <small>Your tasks will appear here.</small>}
        </div>
        <h4>
          Files <span>{files.length}</span>
        </h4>
        <label className="st-filter">
          <Glyph name="search" />
          <input placeholder="Find a file" value={query} onChange={(e) => filter(e.target.value)} />
        </label>
        <div className="st-files">
          {files
            .filter((f) => f.toLowerCase().includes(query.toLowerCase()))
            .map((file) => (
              <button
                key={file}
                title={file}
                aria-current={file === path ? "page" : undefined}
                disabled={busy && editing !== null}
                onClick={() => openFile(file)}
              >
                <Glyph name="code" />
                <span>{file}</span>
                {Object.hasOwn(task!.drafts, file) && <b>M</b>}
              </button>
            ))}
        </div>
        {task && (
          <a
            href={"https://github.com/" + task.project + "/tree/" + task.sha}
            target="_blank"
            rel="noreferrer"
          >
            <Glyph name="git" />
            {task.sha.slice(0, 8)} · {task.limited ? "Partial index" : "Snapshot"} ↗
          </a>
        )}
      </aside>
      <main className="st-chat">
        <header>
          <strong>{task?.title || "New task"}</strong>
          {task?.id && (
            <button disabled={busy} onClick={remove} title="Delete task">
              Delete
            </button>
          )}
        </header>
        <div className="st-log" ref={log}>
          {!task?.turns.length && !run && (
            <div className="st-welcome">
              <span className="st-spark">
                <Icon name="spark" size={24} />
              </span>
              <h1>What should we work on?</h1>
              <p>Ask a question or describe a change. I’ll search {repos.find((r) => r.id === repo)?.name} and plan the next steps.</p>
              {[
                [
                  "search",
                  "Explore the codebase",
                  "Explain the main entry point and trace the data flow.",
                ],
                [
                  "ticket",
                  "Investigate an incident",
                  "Identify the likely cause of the selected incident and how to reproduce it.",
                ],
                [
                  "code",
                  "Build from a discussion",
                  "Implement the requirement in the attached conversation as a focused change.",
                ],
              ].map(([icon, title, task]) => (
                <button
                  key={title}
                  onClick={() => {
                    write(task);
                    input.current?.focus();
                  }}
                >
                  <Glyph name={icon} />
                  {title}
                  <Glyph name="chevron" />
                </button>
              ))}
            </div>
          )}
          {task?.turns.map((turn, i) => (
            <section key={i}>
              <div className="st-question">{turn.question}</div>
              <div className="st-response">
                <strong>
                  <Glyph name="spark" />
                  Resolve AI
                </strong>
                <small>
                  {turn.mode === "code" ? "Proposed change" : turn.mode === "clarify" ? "Question" : "Analysis"}
                  {turn.cached && " · Cached"}
                  {turn.messages
                    ? " · " + turn.messages + (turn.messages === 1 ? " message" : " messages")
                    : ""}
                </small>
              </div>
              <p>{turn.findings.explanation}</p>
              {!!turn.plan?.length && (
                <div className="st-plan">
                  <strong>Plan</strong>
                  <ol>{turn.plan.map((step, n) => <li key={n}>{step}</li>)}</ol>
                </div>
              )}
              <details>
                <summary>Evidence and checks</summary>
                <p>{turn.findings.evidence}</p>
                <p>{turn.findings.verification}</p>
              </details>
              <details>
                <summary>Sources ({turn.sources.length})</summary>
                {turn.sources.map((src, n) => (
                  <button className="st-source" key={n} onClick={() => openFile(src.path, src.start)}>
                    {src.path} · L{src.start}–{src.end}{turn.attachments?.includes(src.path) ? " · Attached" : ""}
                  </button>
                ))}
              </details>
              {turn.proposal ? (
                <button className="st-change" onClick={() => inspect(i)}>
                  <Glyph name="code" />
                  {turn.proposal.path} · {turn.decision === "none" ? "Snippet" : turn.decision}
                  <Glyph name="chevron" />
                </button>
              ) : (
                turn.mode === "code" && (
                  <small>No edit proposed. Add a specific file or requirement.</small>
                )
              )}
            </section>
          ))}
          {run && <div className="st-question">{prompt || "Review attached context"}</div>}
          {stage && (
            <p className="st-busy" role="status">
              <i />
              {stage}…
            </p>
          )}
        </div>
        <div className="st-bottom">
          {error && (
            <p className="st-error" role="alert">
              {error}
            </p>
          )}
          {pending && (
            <div className="st-pending">
              <button onClick={() => inspect(task!.turns.length - 1)}>Review proposal →</button>
              <button disabled={busy} onClick={() => action("reject")}>
                Reject
              </button>
              <button disabled={busy} className="st-primary" onClick={() => action("accept")}>
                Apply to draft
              </button>
            </div>
          )}
          <div className="st-compose">
            <div className="st-context">
              <select
                aria-label="Incident"
                title="Incident"
                disabled={!!task?.id || busy}
                value={ticket}
                onChange={(e) => setTicket(e.target.value)}
              >
                <option value="">+ Incident</option>
                {state.incidents.map((t) => (
                  <option key={t.id} value={t.id}>
                    #{t.number} {t.title}
                  </option>
                ))}
              </select>
              <select
                aria-label="Conversation"
                title="Conversation"
                disabled={!!task?.id || busy}
                value={room}
                onChange={(e) => setRoom(e.target.value)}
              >
                <option value="">+ Chat</option>
                {state.teams
                  .filter((t) => t.member_ids.includes(state.me.id))
                  .map((t) => (
                    <option key={t.id} value={"team:" + t.id}>
                      # {t.name}
                    </option>
                  ))}
                {state.people
                  .filter((p) => p.id !== state.me.id)
                  .map((p) => (
                    <option key={p.id} value={"dm:" + p.id}>
                      {p.name} · {p.email}
                    </option>
                  ))}
              </select>
              <select
                aria-label="Attach repository file"
                disabled={busy || attachments.length >= 4 || !files.length}
                value=""
                onChange={(event) => addFile(event.target.value)}
              >
                <option value="" disabled>+ File</option>
                {files.filter(file => !attachments.includes(file)).map(file =>
                  <option key={file} value={file}>{file}</option>
                )}
              </select>
              {attachments.map(file =>
                <button key={file} disabled={busy} title={file} aria-label={"Remove "+file}
                  onClick={() => attach(old => old.filter(p => p !== file))}>
                  {file.split("/").at(-1)} ×
                </button>
              )}
            </div>
            <textarea
              aria-label="Task"
              ref={input}
              rows={3}
              value={prompt}
              maxLength={3000}
              disabled={!!run}
              onChange={(e) => write(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  send();
                }
              }}
              placeholder={
                pending
                  ? "Review the change before continuing…"
                  : task?.turns.length
                    ? "Ask a follow-up…"
                    : "Describe a task or ask about the repository…"
              }
            />
            <div className="st-actions">
              <span className="st-auto"><Glyph name="spark" /> Automatic · {files.length} files searchable</span>
              {run ? (
                <button
                  className="st-send"
                  aria-label="Stop"
                  onClick={() => {
                    void api(repo, "stop", { run }).catch(() => fail("Unable to stop. Please retry."));
                  }}
                >
                  ■
                </button>
              ) : (
                <button
                  className="st-send"
                  aria-label="Send"
                  disabled={
                    busy || !!pending || !task || editing !== null || !(prompt.trim() || ticket || room || attachments.length)
                  }
                  onClick={send}
                >
                  <Glyph name="arrow" />
                </button>
              )}
            </div>
          </div>
          <small>
            {editing !== null
              ? "Save or cancel your file edit to continue."
              : room
                ? "Claude receives up to 30 recent messages and relevant code."
                : task?.id
                  ? "Claude receives selected context and relevant code. Start a new task to change context."
                  : (task?.model || "Claude") + " · Relevant code and selected context go to Anthropic."}
          </small>
        </div>
      </main>
      <section className="st-review">
        <header>
          {(["source", "proposal", "changes"] as View[]).map((v) => (
            <button
              key={v}
              aria-pressed={view === v}
              disabled={v === "proposal" && !proposal}
              onClick={() => {
                if (canLeave()) {
                  edit(null);
                  setView(v);
                }
              }}
            >
              {v === "source" ? "Code" : v === "proposal" ? "Proposal" : "Changes " + changes.length}
            </button>
          ))}
        </header>
        {task && view === "source" && path && (
          <>
            <div className="st-filebar">
              <span title={path}>{path}</span>
              {editing === null ? (
                <>
                  <button
                    onClick={() => {
                      addFile(path);
                      show("chat");
                    }}
                    disabled={busy || attachments.includes(path) || attachments.length >= 4}
                    title="Attach this file to the next message"
                  >
                    {attachments.includes(path) ? "Attached" : "+ Context"}
                  </button>
                  <button disabled={busy || !!pending} onClick={() => edit(content)}>
                    Edit
                  </button>
                </>
              ) : (
                <>
                  <button disabled={busy} onClick={() => edit(null)}>
                    Cancel
                  </button>
                  <button className="st-primary" disabled={busy} onClick={() => action("save", editing)}>
                    Save draft
                  </button>
                </>
              )}
            </div>
            <SourceEditor
              path={path}
              content={content}
              line={line}
              editable={editing !== null}
              onEdit={edit}
              onSave={() => {
                if (editing !== null) void action("save", editing);
              }}
            />
            <footer>
              <span>
                {Object.hasOwn(task.drafts, path) ? "Private draft" : "Source"} ·{" "}
                {content.split("\n").length} lines
              </span>
              {Object.hasOwn(task.drafts, path) && editing === null && (
                <button
                  disabled={busy || !!pending}
                  onClick={() => {
                    if (confirm("Discard all draft changes for this file?"))
                      void action("save", task.files[path]);
                  }}
                >
                  Revert file
                </button>
              )}
              <button onClick={() => download(path.split("/").at(-1)!, editing ?? content)}>
                Download file
              </button>
            </footer>
          </>
        )}
        {view === "proposal" && proposal && (
          <>
            <div className="st-filebar">
              <span>{proposal.path}</span>
              <small>{proposal.kind === "diff" ? "Matched edit" : "Unmatched snippet"}</small>
            </div>
            <Diff text={proposal.text} />
            <footer>
              {pending && review === task!.turns.length - 1 ? (
                <>
                  <button disabled={busy} onClick={() => action("reject")}>
                    Reject edit
                  </button>
                  <button disabled={busy} className="st-primary" onClick={() => action("accept")}>
                    Apply edit
                  </button>
                </>
              ) : (
                <span>Review and test before use</span>
              )}
              <button
                onClick={() =>
                  download(proposal.kind === "diff" ? "proposal.diff" : "snippet.txt", proposal.text)
                }
              >
                Download
              </button>
            </footer>
          </>
        )}
        {view === "changes" &&
          (patch ? (
            <>
              <div className="st-filebar">
                <span>Draft changes</span>
                <strong>
                  +{statPlus} −{statMinus}
                </strong>
              </div>
              <Diff text={patch} />
              <footer>
                <span>Against {task?.sha.slice(0, 8)}</span>
                <button
                  className="st-primary"
                  onClick={() => download("resolve-" + task?.sha.slice(0, 8) + ".patch", patch)}
                >
                  Export patch
                </button>
              </footer>
            </>
          ) : (
            <p className="st-none">Your saved edits and accepted changes will appear here.</p>
          ))}
      </section>
    </div>
  );
}
function Diff({ text }: { text: string }) {
  return (
    <pre className="st-code st-diff">
      {text.split("\n").map((s, i) => (
        <span
          key={i}
          className={
            s.startsWith("+")
              ? "st-add"
              : s.startsWith("-")
                ? "st-del"
                : s.startsWith("@@")
                  ? "st-highlight"
                  : ""
          }
        >
          {s || " "}
        </span>
      ))}
    </pre>
  );
}
