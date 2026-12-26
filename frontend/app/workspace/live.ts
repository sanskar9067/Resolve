import { useCallback, useEffect, useRef, useState } from "react";

export type Person = {
  id: number;
  name: string;
  email: string;
  role: "Owner" | "Manager" | "Team Member";
};
export type Team = { id: number; name: string; manager_id: number; member_ids: number[] };
export type Ticket = {
  number: number;
  created_at: string;
  id: number;
  team_id: number;
  title: string;
  description: string;
  priority: string;
  status: string;
  reporter_id: number;
  assignee_id: number | null;
  updated_at: string;
  version: number;
};
export type Repo = { id: number; name: string; url: string };
export type State = {
  me: Person & { company_name: string };
  people: Person[];
  teams: Team[];
  incidents: Ticket[];
  repos: Repo[];
};
export type Call = <T = unknown>(action: string, data?: object) => Promise<T>;
type Pending = { resolve: (result: unknown) => void; reject: (reason: Error) => void };

export function useWorkspace() {
  const [state, setState] = useState<State>();
  const [online, setOnline] = useState(false);
  const [blocked, setBlocked] = useState(false);
  const [notices, setNotices] = useState<Record<string, number>>({});
  const [generation, setGeneration] = useState(0);
  const socket = useRef<WebSocket | null>(null);
  const pending = useRef(new Map<number, Pending>());
  const next = useRef(0);

  const call: Call = useCallback(
    <T>(action: string, data = {}) =>
      new Promise<T>((resolve, reject) => {
        const ws = socket.current;
        if (!ws || ws.readyState !== WebSocket.OPEN)
          return reject(new Error("Reconnecting. Try again shortly."));
        const id = ++next.current;
        const timer = setTimeout(() => {
          pending.current.delete(id);
          reject(new Error("No response. Check for changes before retrying."));
          ws.close();
        }, 15000);
        pending.current.set(id, {
          resolve: (result) => {
            clearTimeout(timer);
            resolve(result as T);
          },
          reject: (err) => {
            clearTimeout(timer);
            reject(err);
          },
        });
        ws.send(JSON.stringify({ action, id, data }));
      }),
    [],
  );

  useEffect(() => {
    let active = true,
      retry = 0,
      timer: ReturnType<typeof setTimeout>;
    const requests = pending.current;
    function connect() {
      const scheme = location.protocol === "https:" ? "wss" : "ws";
      const ws = new WebSocket(process.env.NEXT_PUBLIC_WS_URL || scheme + "://" + location.host + "/ws");
      socket.current = ws;
      let refreshing = false,
        dirty = false;
      async function reload() {
        if (refreshing) {
          dirty = true;
          return;
        }
        refreshing = true;
        try {
          do {
            dirty = false;
            const result = await call<State>("snapshot");
            if (!active || ws !== socket.current) return;
            setState(result);
            setOnline(true);
            retry = 0;
          } while (dirty);
        } catch {
          ws.close();
        } finally {
          refreshing = false;
        }
      }
      ws.onmessage = ({ data }) => {
        if (!active) return;
        const msg = JSON.parse(data);
        if (msg.event === "ready") {
          setGeneration((n) => n + 1);
          void reload();
        } else if (msg.event === "changed") void reload();
        else if (msg.event === "ai.progress") {
          window.dispatchEvent(new CustomEvent("resolve-ai-progress", { detail: msg }));
        } else if (msg.event === "chat") {
          const key = msg.kind + ":" + msg.target;
          setNotices((old) => ({ ...old, [key]: (old[key] || 0) + 1 }));
        } else {
          const req = requests.get(msg.id);
          requests.delete(msg.id);
          if (msg.error) req?.reject(new Error(msg.error));
          else req?.resolve(msg.data);
        }
      };
      ws.onclose = ({ code }) => {
        if (!active) return;
        setOnline(false);
        requests.forEach((r) => r.reject(new Error("Disconnected. Check for changes before retrying.")));
        requests.clear();
        if (code === 4401) {
          location.replace("/login?expired=1");
          return;
        }
        if (code === 4403) {
          setBlocked(true);
          return;
        }
        timer = setTimeout(connect, Math.min(10000, 500 * 2 ** retry++));
      };
    }
    connect();
    return () => {
      active = false;
      clearTimeout(timer);
      socket.current?.close();
      requests.forEach((r) => r.reject(new Error("Closed")));
      requests.clear();
    };
  }, [call]);
  return { state, online, blocked, call, notices, generation };
}
