import { useEffect, useRef, useState } from "react";
import { Icon } from "../components/ui-icons";
import type { Call, Repo, State, Team } from "./live";

export type Editor =
  | { kind: "person" | "create" | "repo" }
  | { kind: "team"; team?: Team }
  | { kind: "remove"; repo: Repo };

export function EditorDialog({
  editor,
  state,
  close,
  call,
  online,
}: {
  editor: Editor;
  state: State;
  close: () => void;
  call: Call;
  online: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    const el = dialog.current!;
    el.showModal();
    return () => el.close();
  }, []);
  const { people, teams } = state;
  const team = editor.kind === "team" ? editor.team : undefined;
  const title = {
    person: "Add account",
    team: team ? "Edit team" : "Create team",
    create: "Report an incident",
    repo: "Add repository",
    remove: "Remove repository",
  }[editor.kind];
  const options = people.filter((p) => p.role === "Manager");
  const hasManagers = options.length > 0;
  const locked =
    (editor.kind === "team" && !hasManagers) ||
    (editor.kind === "create" && !teams.length);
  async function submit(form: HTMLFormElement) {
    const fields = new FormData(form);
    const body = Object.fromEntries(fields);
    setError("");
    setBusy(true);
    try {
      switch (editor.kind) {
        case "person":
          await call("person.add", body);
          break;
        case "team":
          await call("team.save", {
            ...body,
            id: team?.id,
            member_ids: fields.getAll("members"),
          });
          break;
        case "repo":
          await call("repo.add", body);
          break;
        case "remove":
          await call("repo.remove", { id: editor.repo.id });
          break;
        case "create":
          await call("incident.create", body);
          break;
      }
      close();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <dialog
      ref={dialog}
      aria-labelledby="editor-title"
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) close();
      }}
    >
      <header>
        <h2 id="editor-title">{title}</h2>
        <button disabled={busy} onClick={close} aria-label="Close">
          <Icon name="close" />
        </button>
      </header>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void submit(e.currentTarget);
        }}
      >
        {editor.kind === "person" && (
          <>
            <label>
              Full name
              <input required name="name" maxLength={100} />
            </label>
            <label>
              Work email
              <input required name="email" type="email" autoComplete="off" />
            </label>
            <label>
              Password
              <input
                required
                name="password"
                type="password"
                autoComplete="new-password"
                minLength={8}
                maxLength={256}
                placeholder="At least 8 characters"
              />
            </label>
            <label>
              Role
              <select name="role">
                <option>Team Member</option>
                <option>Manager</option>
              </select>
            </label>
            <small>
              Share sign-in details privately. Add team members under Teams →
              Edit team to make them available for assignments.
            </small>
          </>
        )}
        {editor.kind === "team" &&
          (!hasManagers ? (
            <p>Create a Manager account under People first.</p>
          ) : (
            <>
              <label>
                Team name
                <input
                  name="name"
                  required
                  maxLength={100}
                  defaultValue={team?.name}
                />
              </label>
              <label>
                Manager
                <select
                  name="manager_id"
                  required
                  defaultValue={team?.manager_id || ""}
                >
                  <option value="" disabled>
                    Select a manager
                  </option>
                  {options.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} · {p.email}
                    </option>
                  ))}
                </select>
              </label>
              <fieldset>
                <legend>Team members</legend>
                {people
                  .filter((p) => p.role === "Team Member")
                  .map((p) => (
                    <label className="choice" key={p.id}>
                      <input
                        type="checkbox"
                        name="members"
                        value={p.id}
                        defaultChecked={team?.member_ids.includes(p.id)}
                      />
                      {p.name} · {p.email}
                    </label>
                  ))}
              </fieldset>
              <small>
                The manager joins the team channel automatically. Removing
                someone also clears their ticket assignments and channel access.
              </small>
            </>
          ))}
        {editor.kind === "repo" && (
          <>
            <label>
              Repository name
              <input
                required
                name="name"
                maxLength={100}
                placeholder="payments-api"
              />
            </label>
            <label>
              HTTPS link
              <input
                required
                name="url"
                type="url"
                placeholder="https://github.com/org/payments-api"
              />
            </label>
            <small>
              Public GitHub repositories support file previews. Other links open
              on the hosting service.
            </small>
          </>
        )}
        {editor.kind === "remove" && (
          <p>
            Remove {editor.repo.name} and delete its Resolve coding tasks and
            drafts for everyone? The GitHub repository will stay intact.
          </p>
        )}
        {editor.kind === "create" &&
          (!teams.length ? (
            <p>
              A workspace owner needs to create a team before you can report
              incidents.
            </p>
          ) : (
            <>
              <label>
                Title
                <input
                  required
                  name="title"
                  maxLength={160}
                  placeholder="What’s happening?"
                />
              </label>
              <label>
                Receiving team
                <select required name="team_id" defaultValue="">
                  <option value="" disabled>
                    Choose any company team
                  </option>
                  {teams.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Priority
                <select name="priority" defaultValue="P2">
                  {["Critical", "High", "Medium", "Low"].map((s, i) => (
                    <option key={s} value={"P" + (i + 1)}>
                      P{i + 1} · {s}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Description
                <textarea
                  name="description"
                  rows={4}
                  maxLength={4000}
                  placeholder="Impact, symptoms and steps taken"
                />
              </label>
            </>
          ))}
        {error && (
          <p className="warning" role="alert">
            {error}
          </p>
        )}
        {!locked && (
          <button className="action" disabled={!online || busy}>
            {busy ? "Saving…" : team ? "Save changes" : title}
          </button>
        )}
      </form>
    </dialog>
  );
}
