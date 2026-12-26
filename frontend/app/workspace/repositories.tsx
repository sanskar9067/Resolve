import { useEffect, useState } from "react";
import { Icon } from "../components/ui-icons";
import type { Repo } from "./live";
import "./repositories.css";

type Entry = { name: string; type: string; size: number };
type Contents =
  | { kind: "directory"; items: Entry[] }
  | { kind: "file"; content: string; size: number }
  | { kind: "unavailable"; reason: string };

function size(bytes: number) {
  return bytes < 1024 ? bytes + " B" : (bytes / 1024).toFixed(1) + " KiB";
}

export default function Repositories({
  repos,
  remove,
}: {
  repos: Repo[];
  remove?: (repo: Repo) => void;
}) {
  const [selected, select] = useState<number>();
  const current = repos.find((r) => r.id === selected);
  if (current) return <Explorer key={current.id} repo={current} back={() => select(undefined)} />;
  return (
    <section className="list">
      {repos.map((r) => {
        const github = /^https:\/\/(www\.)?github\.com\/[^/]+\/[^/]+\/?$/i.test(r.url);
        return (
          <div className="row repo" key={r.id}>
            <Icon name="git" />
            {github ? (
              <button className="browse-name" onClick={() => select(r.id)}>
                <span>
                  {r.name}
                  <small>{r.url}</small>
                </span>
              </button>
            ) : (
              <span>
                {r.name}
                <small>{r.url}</small>
              </span>
            )}
            {github && (
              <button className="browse-action" onClick={() => select(r.id)}>
                Browse files
              </button>
            )}
            <a
              className="source-link"
              href={r.url}
              target="_blank"
              rel="noopener noreferrer"
              aria-label={"Open " + r.name + " externally"}
              title="Open original repository"
            >
              <Icon name="arrow" size={17} />
            </a>
            {remove && <button onClick={() => remove(r)}>Remove</button>}
          </div>
        );
      })}
      {!repos.length && (
        <p className="blank">
          Add a public GitHub repository to browse files. Other HTTPS links open externally.
        </p>
      )}
    </section>
  );
}

function Explorer({ repo, back }: { repo: Repo; back: () => void }) {
  const [path, navigate] = useState<string[]>([]);
  const [refresh, retry] = useState(0);
  const [query, setQuery] = useState("");
  function open(parts: string[]) {
    setQuery("");
    retry(0);
    navigate(parts);
  }
  return (
    <section className="explorer">
      <div className="repo-tools">
        <button onClick={back}>← All repositories</button>
        <span>Default branch</span>
        <button onClick={() => retry((n) => n + 1)}>Refresh</button>
        <a href={repo.url} target="_blank" rel="noopener noreferrer">
          GitHub ↗
        </a>
      </div>
      <div className="crumbs">
        <Icon name="git" size={17} />
        <button onClick={() => open([])}>{repo.name}</button>
        {path.map((part, i) => (
          <span key={i}>
            {" "}
            / <button onClick={() => open(path.slice(0, i + 1))}>{part}</button>
          </span>
        ))}
      </div>
      <Content
        key={JSON.stringify([path, refresh])}
        id={repo.id}
        path={path.join("/")}
        refresh={refresh > 0}
        query={query}
        filter={setQuery}
        child={(name) => open([...path, name])}
        up={path.length ? () => open(path.slice(0, -1)) : undefined}
      />
    </section>
  );
}

function Content({
  id,
  path,
  refresh,
  query,
  filter,
  child,
  up,
}: {
  id: number;
  path: string;
  refresh: boolean;
  query: string;
  filter: (value: string) => void;
  child: (name: string) => void;
  up?: () => void;
}) {
  const [data, setData] = useState<Contents>();
  const [error, setError] = useState("");
  const [copy, setCopy] = useState("Copy");
  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ id: String(id), path, refresh: refresh ? "1" : "0" });
    async function load() {
      try {
        const response = await fetch("/api/repository?" + params, {
          signal: controller.signal,
          cache: "no-store",
        });
        const result = await response.json();
        if (!response.ok) {
          setError(typeof result.detail === "string" ? result.detail : "Unable to load this path.");
          return;
        }
        setData(result);
      } catch {
        if (!controller.signal.aborted) setError("Couldn’t reach Resolve. Try Refresh.");
      }
    }
    void load();
    return () => controller.abort();
  }, [id, path, refresh]);
  if (error)
    return (
      <p className="blank" role="alert">
        {error}
      </p>
    );
  if (!data)
    return (
      <p className="blank" role="status">
        Loading from GitHub…
      </p>
    );
  if (data.kind === "unavailable") return <p className="blank">{data.reason}</p>;
  if (data.kind === "file") {
    const lines = data.content.split("\n");
    if (lines.at(-1) === "") lines.pop();
    return (
      <>
        <div className="repo-tools">
          <button onClick={up}>← Parent folder</button>
          <span>
            {lines.length} lines · {size(data.size)}
          </span>
          <button
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(data.content);
                setCopy("Copied");
              } catch {
                setCopy("Select text to copy");
              }
            }}
          >
            {copy}
          </button>
        </div>
        {lines.length ? (
          <pre className="source-code" tabIndex={0}>
            <code>
              {lines.map((line, i) => (
                <span key={i} data-number={i + 1}>
                  {line || " "}
                </span>
              ))}
            </code>
          </pre>
        ) : (
          <p className="blank">Empty file</p>
        )}
      </>
    );
  }
  const items = data.items.filter((item) => item.name.toLowerCase().includes(query.toLowerCase()));
  return (
    <>
      <div className="repo-tools">
        <input
          type="search"
          placeholder="Filter this folder"
          aria-label="Filter this folder"
          value={query}
          onChange={(e) => filter(e.target.value)}
        />
        <span>
          {items.length} {items.length === 1 ? "entry" : "entries"}
        </span>
      </div>
      {up && (
        <button className="file-entry" onClick={up}>
          ↑ Parent folder
        </button>
      )}
      {items.map((item) => (
        <button key={item.name} className="file-entry" onClick={() => child(item.name)}>
          <Icon name={item.type === "dir" ? "book" : "code"} size={17} />
          <span>{item.name}</span>
          <small>{item.type === "dir" ? "Folder" : size(item.size)}</small>
          <Icon name="chevron" size={15} />
        </button>
      ))}
      {!items.length && <p className="blank">{query ? "No matching files" : "Empty folder"}</p>}
      {data.items.length >= 1000 && (
        <p className="blank">GitHub lists up to 1,000 entries per folder.</p>
      )}
    </>
  );
}
