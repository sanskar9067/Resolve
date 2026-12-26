"use client";

import Link from "next/link";
import IncidentDetail from "./incident-detail";
import { useCallback, useState } from "react";
import { Wordmark, post } from "../components/controls";
import { Icon } from "../components/ui-icons";
import Assistant from "./assistant";
import Chat from "./chat";
import Repositories from "./repositories";
import { EditorDialog, type Editor } from "./forms";
import { useWorkspace } from "./live";
import "./workspace.css";

const tabs = {
  Incidents: "ticket",
  Teams: "users",
  People: "grid",
  Chat: "mail",
  Repositories: "code",
  AI: "spark",
};
type Tab = keyof typeof tabs;

export default function Workspace({
  incidentNumber,
}: {
  incidentNumber?: number;
}) {
  const live = useWorkspace();
  const { state, online, call, notices } = live;
  const [tab, setTab] = useState<Tab>("Incidents");
  const incident = state?.incidents.find((t) => t.number === incidentNumber);
  const [editor, edit] = useState<Editor>();
  const [query, search] = useState("");
  const [filter, filterBy] = useState("");
  const [status, setStatus] = useState("");
  const [seen, setSeen] = useState<Record<string, number>>({});
  const mark = useCallback(
    (key: string, n: number) => setSeen((old) => ({ ...old, [key]: n })),
    [],
  );
  const unread = Object.keys(notices).some((k) => notices[k] > (seen[k] || 0));
  async function logout() {
    try {
      await post("logout", {});
      location.replace("/login");
    } catch {
      window.alert("Unable to sign out. Please try again.");
    }
  }
  if (!state)
    return (
      <main className="resolve hub loading">
        <Wordmark />
        <p>
          {live.blocked
            ? "This address is not in ALLOWED_ORIGINS. Open the configured workspace URL."
            : "Connecting to your workspace…"}
        </p>
        <button onClick={logout}>Sign out</button>
      </main>
    );
  if (tab === "AI")
    return (
      <Assistant
        state={state}
        incident={incident?.id}
        back={() => setTab("Incidents")}
      />
    );
  const { people, teams, me, incidents, repos } = state;
  const owner = me.role === "Owner";
  const myTeams = teams.filter((t) => t.member_ids.includes(me.id));
  const names = new Map(people.map((p) => [p.id, p.name]));
  const teamNames = new Map(teams.map((t) => [t.id, t.name]));
  const term = query.trim().toLowerCase();
  const numberQuery = /^#?\d{6}$/.test(term)
    ? Number(term.replace("#", ""))
    : null;
  const tickets = incidents.filter(
    (t) =>
      (!filter || String(t.team_id) === filter) &&
      (!status || t.status === status) &&
      (numberQuery
        ? t.number === numberQuery
        : [
            t.title,
            "#" + t.number,
            names.get(t.assignee_id || 0),
            teamNames.get(t.team_id),
          ]
            .join(" ")
            .toLowerCase()
            .includes(term)),
  );
  const actions: Partial<Record<Tab, [string, Editor]>> = {
    Incidents: ["New incident", { kind: "create" }],
  };
  if (owner) {
    actions.Teams = ["Create team", { kind: "team" }];
    actions.People = ["Add account", { kind: "person" }];
    actions.Repositories = ["Add repository", { kind: "repo" }];
  }
  const action = actions[tab];
  const subtitle = {
    AI: "Investigate an incident or turn a team discussion into a proposed change.",
    Incidents: "Report an issue to any team and follow it through resolution.",
    Teams: "Meet the teams responsible for your services.",
    People: "Everyone in " + me.company_name,
    Chat: "Your team channels and private conversations.",
    Repositories: "Code repositories shared by your company.",
  };
  return (
    <div className="resolve hub">
      <header className="top">
        <Wordmark />
        <strong>{me.company_name}</strong>
        <span className={online ? "connected" : ""}>
          <i />
          {online ? "Live" : "Reconnecting…"}
        </span>
        <button onClick={logout} title="Sign out">
          <Icon name="logout" size={18} />
          Sign out
        </button>
      </header>
      {incidentNumber ? (
        <IncidentDetail
          key={incidentNumber}
          ticket={incident}
          state={state}
          call={call}
          online={online}
          investigate={() => setTab("AI")}
        />
      ) : (
        <div className="shell">
          <nav>
            {(Object.keys(tabs) as Tab[]).map((k) => (
              <button
                key={k}
                aria-current={k === tab ? "page" : undefined}
                onClick={() => {
                  setTab(k);
                }}
              >
                <Icon name={tabs[k]} size={18} />
                {k}
                {k === "Chat" && unread && <i aria-label="New activity" />}
              </button>
            ))}
            <div className="identity">
              <strong>{me.name}</strong>
              <small>{me.role}</small>
              <small title={me.email}>{me.email}</small>
            </div>
          </nav>
          <main>
            <header className="title">
              <div>
                <h1>{tab}</h1>
                <p>{subtitle[tab]}</p>
              </div>
              {action && (
                <button
                  className="action"
                  disabled={!online}
                  onClick={() => edit(action[1])}
                >
                  <Icon name="plus" size={17} />
                  {action[0]}
                </button>
              )}
            </header>
            {tab === "Incidents" && (
              <>
                <section className="metrics">
                  {["Open", "In progress", "Resolved"].map((s) => (
                    <button
                      key={s}
                      aria-pressed={status === s}
                      onClick={() => setStatus(status === s ? "" : s)}
                    >
                      <span>{s}</span>
                      <strong>
                        {incidents.filter((t) => t.status === s).length}
                      </strong>
                    </button>
                  ))}
                </section>
                <div className="filters">
                  <div className="ticket-search">
                    <Icon name="search" size={18} />
                    <input
                      placeholder="Search by number, title, team or assignee"
                      type="search"
                      aria-label="Search incidents"
                      value={query}
                      onChange={(e) => search(e.target.value)}
                    />
                  </div>
                  <select
                    aria-label="Filter teams"
                    value={filter}
                    onChange={(e) => filterBy(e.target.value)}
                  >
                    <option value="">All teams</option>
                    {teams.map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.name}
                      </option>
                    ))}
                  </select>
                </div>
                <section className="list">
                  {tickets.map((t) => (
                    <Link
                      className="row ticket"
                      prefetch={false}
                      key={t.id}
                      href={`/workspace/incidents/${t.number}`}
                    >
                      <b className={t.priority}>{t.priority}</b>
                      <span>
                        <strong>{t.title}</strong>
                        <small>
                          <span className="ticket-number">#{t.number}</span> ·{" "}
                          {teamNames.get(t.team_id)} ·{" "}
                          {new Date(t.updated_at).toLocaleDateString()}
                        </small>
                      </span>
                      <span>
                        {names.get(t.assignee_id || 0) || "Unassigned"}
                      </span>
                      <em data-status={t.status}>{t.status}</em>
                      <Icon name="chevron" size={16} />
                    </Link>
                  ))}
                  {!tickets.length && (
                    <div className="blank">
                      <Icon name="ticket" size={30} />
                      <h3>
                        {incidents.length
                          ? "No matching incidents"
                          : "No incidents yet"}
                      </h3>
                      {!teams.length && owner ? (
                        <>
                          <p>Add a manager, then create the first team.</p>
                          <button
                            onClick={() =>
                              setTab(
                                people.some((p) => p.role === "Manager")
                                  ? "Teams"
                                  : "People",
                              )
                            }
                          >
                            Continue setup <Icon name="arrow" size={16} />
                          </button>
                        </>
                      ) : (
                        <p>
                          {incidents.length
                            ? "Try a different filter."
                            : "Reports from all teams will appear here."}
                        </p>
                      )}
                    </div>
                  )}
                </section>
              </>
            )}
            {tab === "Teams" && (
              <div className="cards">
                {teams.map((t) => (
                  <article key={t.id}>
                    <header>
                      <h2>{t.name}</h2>
                      {owner && (
                        <button onClick={() => edit({ kind: "team", team: t })}>
                          Edit team
                        </button>
                      )}
                    </header>
                    <small>Managed by {names.get(t.manager_id)}</small>
                    <p>
                      {t.member_ids
                        .filter((i) => i !== t.manager_id)
                        .map((i) => names.get(i))
                        .join(", ") || "No other members"}
                    </p>
                    {myTeams.includes(t) && <em>My team</em>}
                  </article>
                ))}
                {!teams.length && (
                  <p className="blank">
                    No teams yet. Each team needs a manager.
                  </p>
                )}
              </div>
            )}
            {tab === "People" && (
              <section className="list">
                {people.map((p) => (
                  <div className="row person" key={p.id}>
                    <b>{p.name.charAt(0).toUpperCase()}</b>
                    <span>
                      <strong>{p.name}</strong>
                      <small>{p.email}</small>
                    </span>
                    <span>
                      {teams
                        .filter((t) => t.member_ids.includes(p.id))
                        .map((t) => t.name)
                        .join(", ") ||
                        (p.role === "Team Member" ? "No team yet" : "")}
                    </span>
                    <em>{p.role}</em>
                  </div>
                ))}
              </section>
            )}
            {tab === "Repositories" && (
              <Repositories
                repos={repos}
                remove={
                  owner ? (repo) => edit({ kind: "remove", repo }) : undefined
                }
              />
            )}
            {tab === "Chat" && (
              <Chat {...live} state={state} seen={seen} mark={mark} />
            )}
          </main>
        </div>
      )}
      {editor && (
        <EditorDialog
          editor={editor}
          state={state}
          call={call}
          online={online}
          close={() => edit(undefined)}
        />
      )}
    </div>
  );
}
