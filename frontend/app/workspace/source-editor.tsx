import { useEffect, useRef } from "react";
import { basicSetup } from "codemirror";
import { EditorState } from "@codemirror/state";
import { EditorView, keymap } from "@codemirror/view";
import { indentWithTab } from "@codemirror/commands";
import { javascript } from "@codemirror/lang-javascript";
import { css } from "@codemirror/lang-css";
import { html } from "@codemirror/lang-html";
import { python } from "@codemirror/lang-python";
import { json } from "@codemirror/lang-json";
import { markdown } from "@codemirror/lang-markdown";

function language(path: string) {
  const ext = path.split(".").at(-1)?.toLowerCase();
  switch (ext) {
    case "js":
    case "jsx":
    case "tsx":
    case "ts":
      return javascript({ jsx: ext !== "ts", typescript: ext.startsWith("ts") });
    case "py":
      return python();
    case "html":
      return html();
    case "md":
      return markdown();
    case "json":
      return json();
    case "css":
      return css();
    default:
      return [];
  }
}
export default function SourceEditor({
  path,
  content,
  line,
  editable,
  onEdit,
  onSave,
}: {
  path: string;
  content: string;
  line: number;
  editable: boolean;
  onEdit: (text: string) => void;
  onSave: () => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const view = new EditorView({
      parent: container.current!,
      doc: content,
      extensions: [
        basicSetup,
        language(path),
        keymap.of([indentWithTab]),
        EditorState.readOnly.of(!editable),
        EditorView.editable.of(editable),
        EditorView.contentAttributes.of({
          "aria-label": editable ? "File editor" : "Source file",
          tabindex: "0",
        }),
        EditorView.updateListener.of((update) => {
          if (update.docChanged) onEdit(update.state.doc.toString());
        }),
      ],
    });
    if (line > 0 && line <= view.state.doc.lines) {
      const pos = view.state.doc.line(line).from;
      view.dispatch({
        selection: { anchor: pos },
        effects: EditorView.scrollIntoView(pos, { y: "center" }),
      });
    }
    if (editable) view.focus();
    return () => view.destroy();
  }, [path, content, line, editable, onEdit]);
  return (
    <div
      ref={container}
      className="st-cm"
      onKeyDownCapture={(e) => {
        if (editable && (e.metaKey || e.ctrlKey) && e.key === "s") {
          e.preventDefault();
          onSave();
        }
      }}
    />
  );
}
