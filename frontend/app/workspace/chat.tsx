import { useEffect, useRef, useState } from "react";
import { Icon } from "../components/ui-icons";
import type { Call, State } from "./live";

type Message = { id: number; sender_id: number; body: string; created_at: string };
type History = { messages: Message[]; more: boolean };
type Props = {
  state: State;
  call: Call;
  online: boolean;
  notices: Record<string, number>;
  generation: number;
  seen: Record<string, number>;
  mark: (key: string, count: number) => void;
};

export default function Chat(props: Props) {
  const { people, me, teams } = props.state;
  const [selected, select] = useState("");
  const groups = teams
    .filter((t) => t.member_ids.includes(me.id))
    .map((t) => ({
      key: "team:" + t.id,
      name: "# " + t.name,
      detail: t.member_ids.length + " participants",
    }));
  const direct = people
    .filter((p) => p.id !== me.id)
    .map((p) => ({ key: "dm:" + p.id, name: p.name, detail: p.email }));
  const all = [...groups, ...direct];
  const room = all.find((r) => r.key === selected) || all[0];
  function rooms(items: typeof all) {
    return items.map((r) => (
      <button key={r.key} aria-pressed={room.key === r.key} onClick={() => select(r.key)}>
        <span>
          {r.name}
          <small>{r.detail}</small>
        </span>
        {(props.notices[r.key] || 0) > (props.seen[r.key] || 0) && <i aria-label="New activity" />}
      </button>
    ));
  }
  if (!room) return <p className="blank">Add a colleague to start a conversation.</p>;
  return (
    <section className="threads">
      <aside>
        <h3>Team channels</h3>
        {groups.length ? rooms(groups) : <p>Your teams will appear here.</p>}
        <h3>Direct messages</h3>
        {rooms(direct)}
      </aside>
      <Conversation key={room.key} {...props} room={room} />
    </section>
  );
}

function Conversation({
  room,
  state,
  online,
  call,
  generation,
  notices,
  mark,
}: Props & { room: { key: string; name: string; detail: string } }) {
  const [kind, id] = room.key.split(":");
  const [messages, setMessages] = useState<Message[]>([]);
  const [more, setMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const count = notices[room.key] || 0;
  const last = messages.at(-1)?.id;
  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" });
  }, [last]);
  useEffect(() => {
    if (!online) return;
    let active = true;
    call<History>("chat.history", { kind, target: Number(id) })
      .then((result) => {
        if (!active) return;
        setMessages((old) => {
          const first = result.messages[0]?.id;
          if (!first || !old.some((m) => m.id === first)) return result.messages;
          return [...old.filter((m) => m.id < first), ...result.messages];
        });
        setMore(result.more);
        setLoaded(true);
        mark(room.key, count);
      })
      .catch((err) => {
        if (active) setError(err.message);
      });
    return () => {
      active = false;
    };
  }, [call, online, generation, count, kind, id, mark, room.key]);
  async function older() {
    setBusy(true);
    try {
      const result = await call<History>("chat.history", {
        kind,
        target: Number(id),
        before: messages[0].id,
      });
      setMessages((old) => [...result.messages, ...old]);
      setMore(result.more);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function send(form: HTMLFormElement) {
    const body = String(new FormData(form).get("body") || "").trim();
    if (!body || busy) return;
    setBusy(true);
    setError("");
    try {
      await call("chat.send", { kind, target: Number(id), body });
      form.reset();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="conversation">
      <header>
        <strong>{room.name}</strong>
        <small>{room.detail}</small>
      </header>
      <div className="history" role="log">
        {more && (
          <button disabled={busy} onClick={older}>
            Load earlier messages
          </button>
        )}
        {!messages.length && (
          <p className="blank">{loaded ? "Start the conversation." : "Loading conversation…"}</p>
        )}
        {messages.map((m) => (
          <article className={m.sender_id === state.me.id ? "mine" : ""} key={m.id}>
            <small>
              {state.people.find((p) => p.id === m.sender_id)?.name} ·{" "}
              {new Date(m.created_at).toLocaleString()}
            </small>
            <p>{m.body}</p>
          </article>
        ))}
        <div ref={end} />
      </div>
      {error && (
        <p className="warning" role="alert">
          {error}
        </p>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void send(e.currentTarget);
        }}
      >
        <input
          required
          aria-label="Message"
          name="body"
          autoComplete="off"
          maxLength={4000}
          readOnly={busy}
          placeholder={"Message " + room.name}
        />
        <button className="action" disabled={busy || !online}>
          Send <Icon name="arrow" size={16} />
        </button>
      </form>
    </div>
  );
}
