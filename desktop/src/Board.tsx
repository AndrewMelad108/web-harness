import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowUp,
  Bug,
  CheckSquare,
  Download,
  ExternalLink,
  ListChecks,
  Play,
  Plus,
  RotateCcw,
  Search,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import type {
  BoardData,
  Card,
  Column,
  RemovedCard,
  Send,
  State,
} from "./types";
import { api, confirmAction } from "./api";
import { GuardCard } from "./Cards";
import { Modal } from "./Connections";
import { VoiceControls } from "./Voice";

export const columns: [Column, string][] = [
  ["backlog", "Backlog"],
  ["todo", "To do"],
  ["in_progress", "In progress"],
  ["done", "Done"],
];
const trackers: Record<string, string> = {
  "zoho-sprints": "Zoho Sprints",
  linear: "Linear",
  jira: "Jira",
  github: "GitHub Issues",
  youtrack: "YouTrack",
  other: "Another tracker",
};
const scopes: Record<string, string> = {
  mine: "My open tasks",
  sprint: "My tasks in the current sprint",
  all: "Every open task in the project",
};
const PAGE = 50;
const UNDO_MS = 15000;

/** The same move the server makes, so a dropped card does not jump back first. */
export function place(
  cards: Card[],
  id: string,
  column: Column,
  before = "",
): Card[] {
  const card = cards.find((c) => c.id === id);
  if (!card || before === id) return cards;
  const rest = cards.filter((c) => c.id !== id);
  const at = before ? rest.findIndex((c) => c.id === before) : -1;
  rest.splice(at < 0 ? rest.length : at, 0, { ...card, column });
  return rest;
}

export function matching(cards: Card[], query: string) {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  return cards.filter((c) => {
    const text = [c.id, c.key, c.title, c.status, c.sprint, c.type]
      .join(" ")
      .toLowerCase();
    return words.every((w) => text.includes(w));
  });
}

export function importRequest(tool: string, project: string, scope: string) {
  const name = trackers[tool] || tool;
  const where = project.trim() ? `, project "${project.trim()}"` : "";
  return `Import tasks from ${tool === "other" ? "our tracker" : name}${where} into this project's board: ${scopes[scope].toLowerCase()}.`;
}

export function undoLabel(removed: RemovedCard[], columnLabel = "") {
  if (columnLabel) {
    return `Cleared ${removed.length} ${removed.length === 1 ? "card" : "cards"} from ${columnLabel}`;
  }
  if (removed.length === 1) {
    const { id, title } = removed[0].card;
    const short = title.length > 48 ? title.slice(0, 47) + "…" : title;
    return `Deleted ${id}: ${short}`;
  }
  return `Deleted ${removed.length} cards`;
}

export function CardView({
  card,
  canStart,
  open,
  start,
  remove,
  drag,
  drop,
  selecting = false,
  selected = false,
  toggleSelect,
}: {
  card: Card;
  canStart: boolean;
  open: () => void;
  start: () => void;
  remove?: () => void;
  drag: (id: string) => void;
  drop: (before: string) => void;
  selecting?: boolean;
  selected?: boolean;
  toggleSelect?: () => void;
}) {
  const [over, hover] = useState(false);
  return (
    <article
      className={
        "boardCard " +
        card.type +
        (over ? " over" : "") +
        (selecting ? " selecting" : "") +
        (selected ? " selected" : "")
      }
      draggable={!selecting}
      onClick={selecting ? toggleSelect : undefined}
      onDragStart={(e) => {
        if (selecting) return;
        e.dataTransfer.setData("text/plain", card.id);
        e.dataTransfer.effectAllowed = "move";
        drag(card.id);
      }}
      onDragEnd={() => drag("")}
      onDragOver={(e) => {
        if (selecting) return;
        e.preventDefault();
        hover(true);
      }}
      onDragLeave={() => hover(false)}
      onDrop={(e) => {
        if (selecting) return;
        e.preventDefault();
        e.stopPropagation();
        hover(false);
        drop(card.id);
      }}
    >
      <div className="cardTop">
        {selecting && (
          <input
            type="checkbox"
            className="cardCheck"
            checked={selected}
            aria-label={`Select ${card.id}`}
            onClick={(e) => e.stopPropagation()}
            onChange={() => toggleSelect?.()}
          />
        )}
        <button
          type="button"
          className="cardTitle"
          dir="auto"
          onClick={(e) => {
            if (selecting) {
              e.stopPropagation();
              toggleSelect?.();
            } else {
              open();
            }
          }}
        >
          {card.title}
        </button>
      </div>
      <div className="cardMeta">
        {card.type === "bug" ? (
          <Bug aria-label="Bug" />
        ) : card.type === "feature" ? (
          <Sparkles aria-label="Feature" />
        ) : (
          <CheckSquare aria-label="Task" />
        )}
        <small>
          <bdi>{card.key ? `#${card.key.replace(/^#/, "")}` : card.id}</bdi>
        </small>
        {card.status && (
          <small className="cardStatus" title={card.sprint}>
            <bdi>{card.status}</bdi>
          </small>
        )}
        {!selecting && (
          <div className="cardActions">
            {(card.column === "backlog" || card.column === "todo") && (
              <button
                type="button"
                className="cardStart"
                aria-label={`Start ${card.id}`}
                title={
                  canStart
                    ? "Give it to the team"
                    : "The Lead is busy, or a task is still open"
                }
                disabled={!canStart}
                onClick={(e) => {
                  e.stopPropagation();
                  start();
                }}
              >
                <Play />
                Start
              </button>
            )}
            {remove && (
              <button
                type="button"
                className="cardDelete"
                aria-label={`Delete ${card.id}`}
                title="Delete card"
                onClick={(e) => {
                  e.stopPropagation();
                  remove();
                }}
              >
                <Trash2 />
              </button>
            )}
          </div>
        )}
      </div>
    </article>
  );
}

type DraftCard = {
  title: string;
  notes: string;
  column: Column;
  type: string;
};

function NewCardDialog({
  initial,
  add,
  close,
}: {
  initial: DraftCard;
  add: (draft: DraftCard) => Promise<boolean>;
  close: () => void;
}) {
  const [title, setTitle] = useState(initial.title),
    [notes, setNotes] = useState(initial.notes),
    [type, setType] = useState(initial.type),
    [column, setColumn] = useState<Column>(initial.column),
    [saving, setSaving] = useState(false);

  const submit = async () => {
    if (!title.trim() || saving) return;
    setSaving(true);
    try {
      if (await add({ title, notes, column, type })) close();
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal title="New card" close={close}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <label>
          Title
          <textarea
            autoFocus
            dir="auto"
            rows={2}
            required
            maxLength={300}
            placeholder="What needs to be done?"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            onKeyDown={(e) => {
              if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
                e.preventDefault();
                void submit();
              }
            }}
          />
        </label>
        <label>
          Details
          <textarea
            dir="auto"
            rows={5}
            maxLength={8000}
            placeholder="Optional details, acceptance notes, or context…"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            onKeyDown={(e) => {
              if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
                e.preventDefault();
                void submit();
              }
            }}
          />
        </label>
        <div className="boardFields">
          <label>
            Column
            <select
              value={column}
              onChange={(e) => setColumn(e.target.value as Column)}
            >
              {columns.map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Type
            <select value={type} onChange={(e) => setType(e.target.value)}>
              <option value="task">Task</option>
              <option value="bug">Bug</option>
              <option value="feature">Feature</option>
            </select>
          </label>
        </div>
        <footer>
          <button
            type="submit"
            className="primary"
            disabled={!title.trim() || saving}
          >
            <Plus />
            Add card
          </button>
          <button type="button" className="secondary" onClick={close}>
            Cancel
          </button>
        </footer>
      </form>
    </Modal>
  );
}

function CardDialog({
  card,
  change,
  remove,
  close,
  canStart,
  start,
}: {
  card: Card;
  change: (data: object) => Promise<boolean>;
  remove: (card: Card) => Promise<boolean>;
  close: () => void;
  canStart: boolean;
  start: () => void;
}) {
  const [title, setTitle] = useState(card.title),
    [notes, setNotes] = useState(card.notes),
    [type, setType] = useState(card.type),
    [column, setColumn] = useState<Column>(card.column);
  return (
    <Modal title={card.id} close={close}>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          const edited =
            title !== card.title || notes !== card.notes || type !== card.type;
          if (
            edited &&
            !(await change({ action: "edit", id: card.id, title, notes, type }))
          )
            return;
          if (
            column !== card.column &&
            !(await change({ action: "move", id: card.id, column }))
          )
            return;
          close();
        }}
      >
        {card.source && (
          <p>
            {trackers[card.source] || card.source} <bdi>{card.key}</bdi>
            {card.status && (
              <>
                {" · "}
                <bdi>{card.status}</bdi>
              </>
            )}
            {card.sprint && (
              <>
                {" · "}
                <bdi>{card.sprint}</bdi>
              </>
            )}
            {card.url && (
              <a href={card.url} target="_blank" rel="noreferrer noopener">
                {" "}
                Open <ExternalLink className="inline" />
              </a>
            )}
          </p>
        )}
        {card.task && (
          <p>
            Team task <bdi>{card.task}</bdi>
          </p>
        )}
        <label>
          Title
          <textarea
            dir="auto"
            rows={2}
            required
            maxLength={300}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
        </label>
        <label>
          Details
          <textarea
            dir="auto"
            rows={6}
            maxLength={8000}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
        </label>
        <div className="boardFields">
          <label>
            Column
            <select
              value={column}
              onChange={(e) => setColumn(e.target.value as Column)}
            >
              {columns.map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Type
            <select value={type} onChange={(e) => setType(e.target.value)}>
              <option value="task">Task</option>
              <option value="bug">Bug</option>
              <option value="feature">Feature</option>
            </select>
          </label>
        </div>
        <footer>
          <button className="primary" disabled={!title.trim()}>
            Save
          </button>
          {card.column !== "done" && card.column !== "in_progress" && (
            <button type="button" disabled={!canStart} onClick={start}>
              <Play />
              Start with the team
            </button>
          )}
          <button
            type="button"
            className="danger ms-auto"
            onClick={async () => {
              if (await remove(card)) close();
            }}
          >
            <Trash2 />
            Delete
          </button>
        </footer>
      </form>
    </Modal>
  );
}

function ImportDialog({
  board,
  busy,
  close,
  run,
}: {
  board: BoardData;
  busy: boolean;
  close: () => void;
  run: (tool: string, project: string, scope: string) => Promise<void>;
}) {
  const [tool, setTool] = useState(
      board.source.tool || board.trackers[0]?.tool || "zoho-sprints",
    ),
    [project, setProject] = useState(board.source.project || ""),
    [scope, setScope] = useState(
      board.source.scope && board.source.scope in scopes
        ? board.source.scope
        : "mine",
    );
  const ready =
    tool === "github" || board.trackers.some((t) => t.tool === tool);
  return (
    <Modal title="Import tasks" close={close}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void run(tool, project, scope);
        }}
      >
        <p>
          Your Lead reads the tracker and fills the board. Nothing changes in
          the tracker. Import again at any time to update the same cards.
        </p>
        <label>
          From
          <select value={tool} onChange={(e) => setTool(e.target.value)}>
            {Object.entries(trackers).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </label>
        {!ready && (
          <p className="amber">
            No server for it was found in this project. If your Lead cannot read
            it, run <bdi>web-harness connections import</bdi> in your terminal,
            then <bdi>web-harness mcp add</bdi> with its name.
          </p>
        )}
        <label>
          Project there
          <input
            dir="auto"
            maxLength={120}
            placeholder="Its name in the tracker"
            value={project}
            onChange={(e) => setProject(e.target.value)}
          />
        </label>
        <label>
          What to bring
          <select value={scope} onChange={(e) => setScope(e.target.value)}>
            {Object.entries(scopes).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <footer>
          <button className="primary" disabled={busy}>
            <Download />
            {busy ? "The Lead is busy" : "Import"}
          </button>
        </footer>
      </form>
    </Modal>
  );
}

function AddCard({
  column,
  add,
  openDetails,
}: {
  column: Column;
  add: (title: string, column: Column, type: string) => Promise<boolean>;
  openDetails: (draft: DraftCard) => void;
}) {
  const [open, show] = useState(false),
    [title, write] = useState(""),
    [type, setType] = useState("task");
  const close = () => {
    write("");
    setType("task");
    show(false);
  };
  const save = async () => {
    if (title.trim() && (await add(title, column, type))) {
      write("");
    }
  };
  if (!open)
    return (
      <button type="button" className="addCard" onClick={() => show(true)}>
        <Plus />
        Add card
      </button>
    );
  return (
    <form
      className="addCardBox"
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <textarea
        autoFocus
        dir="auto"
        rows={2}
        maxLength={300}
        aria-label="New card title"
        placeholder="Title, then Enter"
        value={title}
        onChange={(e) => write(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            close();
          }
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            void save();
          }
        }}
      />
      <div className="addCardBar">
        <select
          aria-label="Card type"
          value={type}
          onChange={(e) => setType(e.target.value)}
        >
          <option value="task">Task</option>
          <option value="bug">Bug</option>
          <option value="feature">Feature</option>
        </select>
        <button
          type="button"
          className="addCardDetails"
          onClick={() => {
            const draft = { title, notes: "", column, type };
            close();
            openDetails(draft);
          }}
        >
          Details…
        </button>
        <button
          type="submit"
          className="primary ms-auto"
          disabled={!title.trim()}
        >
          Add
        </button>
        <button
          type="button"
          aria-label="Cancel adding card"
          title="Cancel"
          onClick={close}
        >
          <X />
        </button>
      </div>
    </form>
  );
}

type UndoState = {
  label: string;
  entries: RemovedCard[];
};

export function Board({
  path,
  state,
  version,
  send,
  openOffice,
}: {
  path: string;
  state: State;
  version: number;
  send: Send;
  openOffice: () => void;
}) {
  const [board, set] = useState<BoardData>(),
    [error, fail] = useState(""),
    [query, search] = useState(""),
    [opened, open] = useState(""),
    [creating, setCreating] = useState<DraftCard | null>(null),
    [importing, showImport] = useState(false),
    [selecting, setSelecting] = useState(false),
    [selected, setSelected] = useState<Set<string>>(() => new Set()),
    [undo, setUndo] = useState<UndoState | null>(null),
    [restoring, setRestoring] = useState(false),
    [dragged, drag] = useState(""),
    [target, aim] = useState(""),
    [limits, more] = useState<Record<string, number>>({}),
    [text, write] = useState(""),
    [asked, ask] = useState(false);
  const turn = useRef(0),
    form = useRef<HTMLFormElement>(null);

  const load = useCallback(async () => {
    const mine = ++turn.current;
    try {
      const next = await api<BoardData>(path + "/board");
      if (mine !== turn.current) return;
      set(next);
      setSelected((prev) => {
        if (!prev.size) return prev;
        const alive = new Set(next.cards.map((c) => c.id));
        const pruned = new Set([...prev].filter((id) => alive.has(id)));
        return pruned.size === prev.size ? prev : pruned;
      });
      fail("");
    } catch (e) {
      if (mine === turn.current) fail(String(e));
    }
  }, [path]);

  useEffect(() => {
    void load();
    return () => {
      turn.current++;
    };
  }, [load, version]);

  useEffect(() => {
    setUndo(null);
    setSelecting(false);
    setSelected(new Set());
    open("");
    setCreating(null);
  }, [path]);

  useEffect(() => {
    if (!undo) return;
    const timer = window.setTimeout(() => setUndo(null), UNDO_MS);
    return () => clearTimeout(timer);
  }, [undo]);

  useEffect(() => {
    if (!selecting || opened || creating || importing) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setSelecting(false);
        setSelected(new Set());
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selecting, opened, creating, importing]);

  const post = async <T,>(data: object): Promise<T | null> => {
    fail("");
    try {
      const result = await api<T>(path + "/board", data);
      await load();
      return result;
    } catch (e) {
      fail(String(e));
      await load();
      return null;
    }
  };

  const change = async (data: object) => (await post(data)) !== null;

  const tell = async (message: string) => {
    const ok = await send("chat", { text: message });
    if (ok) ask(true);
    return ok;
  };

  const start = async (card: Card) => {
    if (await tell(`Start board card ${card.id}.`)) openOffice();
  };

  const move = (column: Column, before = "") => {
    aim("");
    if (!dragged || !board) return;
    turn.current++; // an older answer must not undo what is on screen
    set({ ...board, cards: place(board.cards, dragged, column, before) });
    void change({ action: "move", id: dragged, column, before });
    drag("");
  };

  const removeOne = async (card: Card) => {
    if (
      card.task &&
      card.column === "in_progress" &&
      !(await confirmAction(
        `${card.id} is linked to team task ${card.task}. Delete this card from the board?`,
      ))
    ) {
      return false;
    }
    const res = await post<{ removed?: RemovedCard[] }>({
      action: "remove",
      id: card.id,
    });
    if (!res) return false;
    if (opened === card.id) open("");
    if (res.removed?.length) {
      setUndo({ label: undoLabel(res.removed), entries: res.removed });
    }
    return true;
  };

  const removeSelected = async () => {
    const ids = [...selected];
    if (!ids.length) return;
    const n = ids.length;
    if (
      !(await confirmAction(
        `Delete ${n} selected ${n === 1 ? "card" : "cards"} from the board?`,
      ))
    ) {
      return;
    }
    const res = await post<{ removed?: RemovedCard[] }>({
      action: "remove",
      ids,
    });
    if (!res) return;
    setSelected(new Set());
    setSelecting(false);
    if (res.removed?.length) {
      setUndo({ label: undoLabel(res.removed), entries: res.removed });
    }
  };

  const clearColumn = async (column: Column, label: string, count: number) => {
    if (!count) return;
    if (
      !(await confirmAction(
        `Clear all ${count} ${count === 1 ? "card" : "cards"} in ${label}?`,
      ))
    ) {
      return;
    }
    const res = await post<{ removed?: RemovedCard[] }>({
      action: "clear",
      column,
    });
    if (!res) return;
    if (res.removed?.length) {
      setUndo({ label: undoLabel(res.removed, label), entries: res.removed });
    }
  };

  const runUndo = async () => {
    if (!undo || restoring) return;
    setRestoring(true);
    try {
      const ok = await change({ action: "restore", cards: undo.entries });
      if (ok) setUndo(null);
    } finally {
      setRestoring(false);
    }
  };

  const toggleCard = (id: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const cards = board?.cards || [];
  const shown = matching(cards, query);
  const card = cards.find((c) => c.id === opened);
  const canStart = !state.busy && !state.task;
  const reply = state.partial || state.messages.at(-1)?.text || "";
  const allVisibleSelected =
    shown.length > 0 && shown.every((c) => selected.has(c.id));

  return (
    <section className="board" aria-label="Task board">
      <header className="row boardHeader">
        <label className="boardSearch">
          <Search />
          <input
            type="search"
            dir="auto"
            aria-label="Filter cards"
            placeholder="Filter by title, key or status…"
            value={query}
            onChange={(e) => search(e.target.value)}
          />
        </label>
        {error && <small role="alert">{error}</small>}
        <div className="boardHeaderActions ms-auto">
          <button
            type="button"
            className="primary"
            onClick={() =>
              setCreating({
                title: "",
                notes: "",
                column: "todo",
                type: "task",
              })
            }
          >
            <Plus />
            New card
          </button>
          <button
            type="button"
            className={selecting ? "chosen" : "secondary"}
            aria-pressed={selecting}
            disabled={!cards.length && !selecting}
            onClick={() => {
              setSelecting((on) => !on);
              setSelected(new Set());
            }}
          >
            <ListChecks />
            {selecting ? "Done" : "Select"}
          </button>
          <button
            type="button"
            className="secondary"
            onClick={() => showImport(true)}
          >
            <Download />
            Import tasks
          </button>
        </div>
      </header>
      {selecting && (
        <div className="boardBulkBar" role="region" aria-label="Bulk actions">
          <strong>{selected.size} selected</strong>
          <button
            type="button"
            className="secondary"
            disabled={!shown.length}
            onClick={() =>
              setSelected(
                allVisibleSelected
                  ? new Set()
                  : new Set(shown.map((c) => c.id)),
              )
            }
          >
            {allVisibleSelected
              ? "Clear selection"
              : `Select all (${shown.length})`}
          </button>
          <button
            type="button"
            className="danger ms-auto"
            disabled={!selected.size}
            onClick={() => void removeSelected()}
          >
            <Trash2 />
            Delete selected
          </button>
          <button
            type="button"
            className="secondary"
            onClick={() => {
              setSelecting(false);
              setSelected(new Set());
            }}
          >
            Cancel
          </button>
        </div>
      )}
      {undo && (
        <div className="boardUndo" role="status" aria-live="polite">
          <span dir="auto">{undo.label}</span>
          <button
            type="button"
            className="primary ms-auto"
            disabled={restoring}
            onClick={() => void runUndo()}
          >
            <RotateCcw />
            Undo
          </button>
          <button
            type="button"
            aria-label="Dismiss undo"
            onClick={() => setUndo(null)}
          >
            <X />
          </button>
        </div>
      )}
      <div className="boardColumns">
        {columns.map(([key, label]) => {
          const all = shown.filter((c) => c.column === key);
          // The newest finished work first; the other columns keep your order.
          if (key === "done") all.reverse();
          const limit = limits[key] || PAGE;
          const filtering = Boolean(query.trim());
          return (
            <section
              key={key}
              aria-label={label}
              className={
                "boardColumn " +
                key +
                (target === key && dragged ? " over" : "")
              }
              onDragOver={(e) => {
                if (selecting) return;
                e.preventDefault();
                aim(key);
              }}
              onDrop={(e) => {
                if (selecting) return;
                e.preventDefault();
                move(key);
              }}
            >
              <h3>
                <i />
                {label}
                <small>{all.length}</small>
                {all.length > 0 && !selecting && (
                  <button
                    type="button"
                    className="colClear"
                    aria-label={`Clear ${label}`}
                    title={
                      filtering
                        ? "Clear filter before clearing column"
                        : `Clear all cards in ${label}`
                    }
                    disabled={filtering}
                    onClick={() => void clearColumn(key, label, all.length)}
                  >
                    <Trash2 />
                  </button>
                )}
              </h3>
              <div className="scroll boardCards">
                {all.slice(0, limit).map((c) => (
                  <CardView
                    key={c.id}
                    card={c}
                    canStart={canStart}
                    selecting={selecting}
                    selected={selected.has(c.id)}
                    toggleSelect={() => toggleCard(c.id)}
                    open={() => open(c.id)}
                    start={() => void start(c)}
                    remove={() => void removeOne(c)}
                    drag={drag}
                    drop={(before) => move(key, key === "done" ? "" : before)}
                  />
                ))}
                {all.length > limit && (
                  <button
                    type="button"
                    className="addCard"
                    onClick={() => more({ ...limits, [key]: limit + PAGE })}
                  >
                    Show {Math.min(PAGE, all.length - limit)} more
                  </button>
                )}
                {!all.length && (
                  <p className="boardEmpty">
                    {query ? "No match" : "No cards yet"}
                  </p>
                )}
              </div>
              {!selecting && (
                <AddCard
                  column={key}
                  add={(title, column, type) =>
                    change({ action: "add", title, column, type })
                  }
                  openDetails={(draft) => setCreating(draft)}
                />
              )}
            </section>
          );
        })}
      </div>
      <div className="boardLead">
        {state.approvals.map((a) => (
          <GuardCard key={a.id} approval={a} send={send} />
        ))}
        {(asked || state.busy) && reply && (
          <div className="boardReply">
            <b>Lead</b>
            <p dir="auto" aria-live="polite">
              {reply}
            </p>
            <button type="button" onClick={openOffice}>
              Open chat
            </button>
          </div>
        )}
        <form
          className="composer"
          ref={form}
          onSubmit={async (e) => {
            e.preventDefault();
            if (text.trim() && !state.busy && (await tell(text))) write("");
          }}
        >
          <textarea
            aria-label="Ask your Lead about the board"
            placeholder="Ask your Lead: add a task to…, move B3 to done, remove B3, import my tasks…"
            rows={1}
            dir="auto"
            value={text}
            onChange={(e) => write(e.target.value)}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                !e.shiftKey &&
                !e.nativeEvent.isComposing
              ) {
                e.preventDefault();
                form.current?.requestSubmit();
              }
            }}
          />
          <VoiceControls
            disabled={state.busy}
            onText={(spoken) =>
              write((prev) =>
                prev.trim() ? `${prev.trim()} ${spoken}` : spoken,
              )
            }
          />
          <button
            aria-label="Send message"
            disabled={!text.trim() || state.busy}
            className="primary"
          >
            <ArrowUp />
          </button>
        </form>
      </div>
      {creating && (
        <NewCardDialog
          initial={creating}
          add={(draft) => change({ action: "add", ...draft })}
          close={() => setCreating(null)}
        />
      )}
      {card && (
        <CardDialog
          key={card.id}
          card={card}
          change={change}
          remove={removeOne}
          close={() => open("")}
          canStart={canStart}
          start={() => void start(card)}
        />
      )}
      {importing && board && (
        <ImportDialog
          board={board}
          busy={state.busy}
          close={() => showImport(false)}
          run={async (tool, project, scope) => {
            await change({ action: "source", tool, project, scope });
            if (await tell(importRequest(tool, project, scope)))
              showImport(false);
          }}
        />
      )}
    </section>
  );
}
