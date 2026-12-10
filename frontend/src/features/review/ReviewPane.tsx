// A document with feedback rounds: select text or a block to comment on it (md4h rounds).
// Used by workspace reports and review packages; where the rounds live is up to `api`.
import { type QueryKey, type UseQueryOptions, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ClipboardCopy, History, Lock, MessageSquarePlus, Pencil, Plus, Trash2, Undo2, X } from "lucide-react";
import { type CSSProperties, type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { ApiError } from "../../lib/api";
import { treeQuery } from "../knowledge/api";
import { flattenFiles } from "../knowledge/links";
import { MarkdownView } from "../knowledge/MarkdownView";
import type { FeedbackItem, Region, RoundData, RoundInfo, Scope, Sealed } from "../workspaces/api";
import {
  type Block,
  blockAt,
  formatTime,
  itemsAt,
  type LineRange,
  merge,
  oneLine,
  rangeLabel,
  shorten,
  sourceSlice,
} from "../workspaces/review";
import { regionLabel } from "./regions";
import { loadSplit, saveSplit, snapSplit, splitAt, splitFor, splitMode } from "./split";
import { buttonBase, buttonClass, inputClass, Segmented } from "../../components/ui";

export type NewItem = {
  start_line: number;
  end_line: number;
  scope: Scope;
  feedback: string;
  quote?: string;
  region?: Region; // "rendered-region": an area of the rendered view
};

/** What a preview gets to show comments on areas and to add new ones. */
export type PreviewContext = {
  items: FeedbackItem[];
  reviewing: boolean;
  focus: string | null;
  onRegion: (region: Region, text: string) => void;
  onPick: (id: string) => void;
};

/** Where the rounds of one document live. */
export type RoundsApi = {
  invalidate: QueryKey; // invalidated after every change (the document and its round list)
  // eslint-disable-next-line @typescript-eslint/no-explicit-any -- query keys differ per caller
  round: (id: string) => UseQueryOptions<RoundData, Error, RoundData, any>;
  start: () => Promise<RoundData>;
  add: (round: string, item: NewItem) => Promise<RoundData>;
  update: (round: string, id: string, feedback: string) => Promise<RoundData>;
  remove: (round: string, id: string) => Promise<RoundData>; // removing an edit takes it back
  // change a text of the document itself; the change becomes an "edit" item of the open draft
  edit?: (field: string, text: string, note?: string) => Promise<{ changed: boolean; round: RoundData | null }>;
  seal?: (round: string) => Promise<Sealed>; // without it, rounds are finished elsewhere (e.g. "Send feedback")
  discard: (round: string) => Promise<unknown>;
};

export const btn =
  buttonBase;
const TOP_BLOCK = "article > [data-ls]";
const EDIT_BLOCK = "li[data-ls], article > [data-ls]"; // what a block of `blocks` is rendered as
const EDIT_UI = "[data-edit-ui]";

type Place = { top: number; left: number; width: number; height: number };
type BlockAt = { block: Block; place: Place };

const storage = () => {
  try {
    return window.localStorage;
  } catch {
    return undefined;
  }
};

type Target = { scope: Scope; range: LineRange; quote: string; region?: Region };
type Selection = { text: string; range: LineRange; block: LineRange; top: number; left: number };

const lines = (el: Element): LineRange => ({
  start: Number(el.getAttribute("data-ls")),
  end: Number(el.getAttribute("data-le")),
});

const elementOf = (node: Node | null): Element | null =>
  node ? (node.nodeType === Node.ELEMENT_NODE ? (node as Element) : node.parentElement) : null;

export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

export function errorText(e: unknown): string {
  return e instanceof ApiError || e instanceof Error ? e.message : String(e);
}

type Props = {
  content: string;
  path: string; // vault path of the document (resolves relative links)
  rounds: RoundInfo[];
  api: RoundsApi;
  canReview: boolean; // e.g. archived reports cannot get feedback
  title: ReactNode; // left part of the toolbar
  actions?: ReactNode; // extra buttons in the toolbar
  preview?: ReactNode | ((ctx: PreviewContext) => ReactNode); // the rendered view, beside the content
  previewLabel?: string; // what the view is called on its layout button
  blocks?: Block[]; // texts that can be edited in place (needs `api.edit`)
  sealedNote?: (result: Sealed) => ReactNode; // what to show after finishing a round
};

export function ReviewPane({
  content,
  path,
  rounds,
  api,
  canReview,
  title,
  actions,
  preview,
  previewLabel = "View",
  blocks = [],
  sealedNote,
}: Props) {
  const queryClient = useQueryClient();
  const tree = useQuery(treeQuery);
  const files = useMemo(() => (tree.data ? flattenFiles(tree.data) : []), [tree.data]);

  const draftInfo = rounds.find((r) => r.editable);
  const staleDraft = rounds.find((r) => r.state === "draft" && r.stale);
  const [roundId, setRoundId] = useState<string | null>(null);
  const shownRound = roundId ?? draftInfo?.round ?? null;
  const round = useQuery({ ...api.round(shownRound ?? ""), enabled: canReview && shownRound !== null });
  const reviewing = Boolean(round.data?.editable);

  const [target, setTarget] = useState<Target | null>(null);
  const [selection, setSelection] = useState<Selection | null>(null);
  const [hovered, setHovered] = useState<{ range: LineRange; top: number } | null>(null);
  const [sealed, setSealed] = useState<Sealed | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [focus, setFocus] = useState<string | null>(null); // a comment picked in the list or the view
  const boxRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLElement>(null);
  const areaRef = useRef<HTMLDivElement>(null);

  // how the text and the view share the width; dragged with the divider between them
  const [layout, setLayout] = useState(() => loadSplit(storage()));
  const [dragging, setDragging] = useState(false);
  const mode = splitMode(layout.split);
  const settle = (split: number) => {
    const next = { split, last: split > 0 && split < 100 ? split : layout.last };
    setLayout(next);
    saveSplit(storage(), next);
  };
  const dragTo = (e: React.PointerEvent) => {
    const rect = areaRef.current?.getBoundingClientRect();
    return rect ? splitAt(e.clientX, rect.left, rect.width) : layout.split;
  };

  // texts of the document the owner can change in place
  const canEdit = canReview && Boolean(api.edit) && blocks.length > 0;
  const [hoverBlock, setHoverBlock] = useState<BlockAt | null>(null);
  const [editing, setEditing] = useState<BlockAt | null>(null);

  const refresh = async (data?: RoundData) => {
    if (data) queryClient.setQueryData(api.round(data.round).queryKey, data);
    await queryClient.invalidateQueries({ queryKey: api.invalidate });
  };

  const run = async <T,>(action: () => Promise<T>): Promise<T | undefined> => {
    setError(null);
    try {
      return await action();
    } catch (e) {
      setError(errorText(e));
      await queryClient.invalidateQueries({ queryKey: api.invalidate });
      return undefined;
    }
  };

  const start = () =>
    run(async () => {
      const data = await api.start();
      setRoundId(data.round);
      setSealed(null);
      await refresh(data);
    });

  const finish = () =>
    run(async () => {
      if (!round.data || !api.seal) return;
      const result = await api.seal(round.data.round);
      setSealed(result);
      setRoundId(result.round);
      await refresh(result);
    });

  const discard = (id: string) =>
    run(async () => {
      if (!window.confirm("Discard this feedback draft and all its comments?")) return;
      await api.discard(id);
      setRoundId(null);
      setTarget(null);
      await refresh();
    });

  // Mark blocks that carry feedback and show the IDs in the gutter.
  useEffect(() => {
    const box = boxRef.current;
    if (!box) return;
    const items = round.data?.items ?? [];
    box.querySelectorAll(TOP_BLOCK).forEach((el) => {
      const ids = itemsAt(items, lines(el)).map((i) => i.id);
      if (ids.length) el.setAttribute("data-fb", ids.join(" "));
      else el.removeAttribute("data-fb");
    });
  }, [round.data, content]);

  // Escape closes the selection toolbar and the composer.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setSelection(null);
        setTarget(null);
        setEditing(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const onSelect = () => {
    if (!reviewing || !boxRef.current) return;
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || sel.rangeCount === 0) return setSelection(null);
    const range = sel.getRangeAt(0);
    const box = boxRef.current;
    const startEl = elementOf(range.startContainer)?.closest("[data-ls]");
    const endEl = elementOf(range.endContainer)?.closest("[data-ls]");
    const startTop = elementOf(range.startContainer)?.closest(TOP_BLOCK);
    const endTop = elementOf(range.endContainer)?.closest(TOP_BLOCK);
    if (!startEl || !endEl || !startTop || !endTop || !box.contains(startEl) || !box.contains(endEl)) {
      return setSelection(null);
    }
    const rect = range.getBoundingClientRect();
    const boxRect = box.getBoundingClientRect();
    setSelection({
      text: sel.toString(),
      range: merge(lines(startEl), lines(endEl)),
      block: merge(lines(startTop), lines(endTop)),
      top: rect.bottom - boxRect.top + box.scrollTop + 6,
      left: Math.max(0, rect.left - boxRect.left),
    });
  };

  const onHover = (e: React.MouseEvent) => {
    const box = boxRef.current;
    const el = e.target as Element;
    if (!box || el.closest?.(EDIT_UI)) return;
    const boxRect = box.getBoundingClientRect();
    if (canEdit && !editing) {
      const node = el.closest?.(EDIT_BLOCK) as HTMLElement | null;
      if (node && box.contains(node)) {
        const found = blockAt(blocks, lines(node).start);
        const rect = node.getBoundingClientRect();
        const place = {
          top: rect.top - boxRect.top + box.scrollTop,
          left: rect.left - boxRect.left,
          width: rect.width,
          height: rect.height,
        };
        setHoverBlock((h) => (found ? (h?.block.start === found.start ? h : { block: found, place }) : null));
      }
    }
    if (!reviewing) return;
    const block = el.closest?.(TOP_BLOCK) as HTMLElement | null;
    if (!block || !box.contains(block)) return;
    const top = block.getBoundingClientRect().top - boxRect.top + box.scrollTop;
    setHovered((h) => (h && h.range.start === lines(block).start ? h : { range: lines(block), top }));
  };

  const saveEdit = (text: string, note: string) =>
    run(async () => {
      const field = editing?.block.field;
      if (!api.edit || !field) return;
      if (oneLine(text) === oneLine(editing.block.text ?? "")) return setEditing(null);
      const result = await api.edit(field, text, note.trim() || undefined);
      setEditing(null);
      setHoverBlock(null);
      if (result.round) {
        setRoundId(result.round.round);
        setSealed(null);
      }
      await refresh(result.round ?? undefined);
    });

  const pick = (scope: Scope, range: LineRange, quote: string) => {
    setTarget({ scope, range, quote });
    setSelection(null);
    window.getSelection()?.removeAllRanges();
  };

  const scrollTo = (item: FeedbackItem) => {
    setFocus(item.id);
    if (item.region) return; // the preview scrolls to its area
    const block = [...(boxRef.current?.querySelectorAll(TOP_BLOCK) ?? [])].find(
      (el) => lines(el).end >= item.start_line,
    );
    block?.scrollIntoView({ behavior: "smooth", block: "center" });
  };

  const showPanel = canReview && (round.data !== undefined || rounds.length > 0);
  const edits = round.data?.items.filter((i) => i.scope === "edit").length ?? 0;
  const previewContent =
    typeof preview === "function"
      ? preview({
          items: round.data?.items ?? [],
          reviewing,
          focus,
          onRegion: (region, text) => {
            setTarget({ scope: "rendered-region", range: { start: 0, end: 0 }, quote: text, region });
            setSelection(null);
          },
          onPick: (id) => {
            setFocus(id);
            panelRef.current?.querySelector(`[data-item="${id}"]`)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
          },
        })
      : preview;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex flex-wrap items-center gap-2 border-b border-slate-200 px-4 py-2 dark:border-slate-800">
        <div className="min-w-0 flex-1 truncate text-sm text-slate-500">{title}</div>
        {actions}
        {preview && (
          <Segmented
            size="sm"
            label="Layout"
            value={mode}
            onChange={(m) => settle(splitFor(m, layout.last))}
            options={[
              { id: "text", label: "Text", title: "Only the text" },
              { id: "split", label: "Split", title: "Text and view side by side; drag the divider to resize" },
              { id: "view", label: previewLabel, title: `Only the ${previewLabel}` },
            ]}
          />
        )}
        {canReview && !reviewing && !staleDraft && (
          <button onClick={start} className={`${buttonClass("primary")}`}>
            <MessageSquarePlus className="size-4" /> {draftInfo ? "Resume feedback" : "Start feedback"}
          </button>
        )}
        {reviewing && round.data && (
          <>
            <span className="text-xs text-slate-400">
              {[
                round.data.items.length > edits || edits === 0 ? plural(round.data.items.length - edits, "comment") : "",
                edits > 0 ? plural(edits, "edit") : "",
              ]
                .filter(Boolean)
                .join(" · ")}
            </span>
            {api.seal && (
              <button
                onClick={finish}
                disabled={round.data.items.length === 0}
                className={`${buttonClass("primary")}`}
                title="Seal this round"
              >
                <Check className="size-4" /> Finish
              </button>
            )}
            <button
              onClick={() => discard(round.data!.round)}
              className={`${btn} text-slate-400 hover:bg-red-50 hover:text-red-600 dark:hover:bg-red-950`}
              aria-label="Discard draft"
            >
              <Trash2 className="size-4" />
            </button>
          </>
        )}
      </header>

      {staleDraft && (
        <div className="flex flex-wrap items-center gap-2 border-b border-amber-300 bg-amber-50 px-4 py-2 text-sm dark:border-amber-800 dark:bg-amber-950">
          <span className="flex-1">
            This document changed after a feedback draft was started, so the draft can no longer be finished.
          </span>
          <button className={`${btn} bg-amber-600 text-white`} onClick={() => discard(staleDraft.round)}>
            Discard draft ({staleDraft.items})
          </button>
        </div>
      )}
      {error && (
        <div className="flex items-center gap-2 border-b border-red-200 bg-red-50 px-4 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950 dark:text-red-300">
          <span className="flex-1">{error}</span>
          <button onClick={() => setError(null)} aria-label="Dismiss">
            <X className="size-4" />
          </button>
        </div>
      )}
      {reviewing && (
        <p className="border-b border-slate-200 bg-accent-50 px-4 py-1.5 text-xs text-accent-800 dark:border-slate-800 dark:bg-accent-950 dark:text-accent-200">
          Feedback mode: select text to comment on it, or use + beside a block
          {typeof preview === "function" ? "; mark an area in the view to comment on the layout" : ""}.{" "}
          {canEdit
            ? "The pencil beside a text changes it right away; the change is kept here as feedback."
            : "The document itself stays unchanged."}
        </p>
      )}

      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto lg:flex-row lg:overflow-hidden">
        <div
          ref={areaRef}
          style={{ "--split": `${layout.split}%` } as CSSProperties}
          className={`flex shrink-0 flex-col lg:min-h-0 lg:min-w-0 lg:flex-1 lg:shrink lg:flex-row ${dragging ? "select-none" : ""}`}
        >
          <div
            ref={boxRef}
            className={`relative shrink-0 lg:min-h-0 lg:overflow-x-hidden lg:overflow-y-auto ${
              !previewContent || mode === "text"
                ? "lg:min-w-0 lg:flex-1 lg:shrink"
                : mode === "view"
                  ? "hidden"
                  : "lg:w-[var(--split)]"
            }`}
            onMouseUp={onSelect}
            onTouchEnd={() => setTimeout(onSelect, 0)}
            onMouseMove={onHover}
            onMouseLeave={() => {
              setHovered(null);
              setHoverBlock(null);
            }}
          >
            <div className={`mx-auto max-w-3xl py-6 pr-10 wrap-anywhere ${round.data ? "pl-14" : "pl-4 sm:pl-8"}`}>
              <MarkdownView content={content} path={path} files={files} sourceLines />
            </div>

            {reviewing && hovered && !selection && !editing && (
              <button
                onClick={() => pick("blocks", hovered.range, sourceSlice(content, hovered.range))}
                style={{ top: hovered.top }}
                className="absolute left-2 z-10 rounded-md bg-white p-1 text-slate-400 shadow ring-1 ring-slate-200 hover:text-accent-600 dark:bg-slate-900 dark:ring-slate-700"
                title={`Comment on this block (${rangeLabel(hovered.range)})`}
              >
                <Plus className="size-4" />
              </button>
            )}
            {canEdit && hoverBlock && !editing && !selection && (
              <BlockHandle
                at={hoverBlock}
                onEdit={() => {
                  setEditing(hoverBlock);
                  setSelection(null);
                  window.getSelection()?.removeAllRanges();
                }}
              />
            )}
            {editing && (
              <BlockEditor key={editing.block.field} at={editing} onSave={saveEdit} onCancel={() => setEditing(null)} />
            )}
            {selection && (
              <div
                style={{ top: selection.top, left: selection.left }}
                className="absolute z-20 flex gap-1 rounded-lg bg-white p-1 shadow-lg ring-1 ring-slate-200 dark:bg-slate-900 dark:ring-slate-700"
              >
                <button
                  className={`${btn} px-2 py-1 hover:bg-slate-100 dark:hover:bg-slate-800`}
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => pick("rendered-text", selection.range, selection.text)}
                >
                  Comment text
                </button>
                <button
                  className={`${btn} px-2 py-1 hover:bg-slate-100 dark:hover:bg-slate-800`}
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => pick("blocks", selection.block, sourceSlice(content, selection.block))}
                  title="Comment on the whole block(s), with their exact source"
                >
                  Comment block
                </button>
              </div>
            )}
          </div>

          {previewContent && (
            <div
              role="separator"
              aria-orientation="vertical"
              aria-label="Resize text and view"
              title="Drag to resize; double-click for both side by side"
              className={`hidden w-1.5 shrink-0 cursor-col-resize touch-none transition-colors lg:block ${
                dragging ? "bg-accent-500" : "bg-slate-200 hover:bg-accent-400 dark:bg-slate-800 dark:hover:bg-accent-600"
              }`}
              onPointerDown={(e) => {
                if (e.button !== 0) return;
                e.preventDefault();
                e.currentTarget.setPointerCapture(e.pointerId);
                setDragging(true);
              }}
              onPointerMove={(e) => dragging && setLayout({ ...layout, split: dragTo(e) })}
              onPointerUp={(e) => {
                if (!dragging) return;
                setDragging(false);
                settle(snapSplit(dragTo(e)));
              }}
              onPointerCancel={() => {
                setDragging(false);
                settle(snapSplit(layout.split));
              }}
              onDoubleClick={() => settle(splitFor("split", layout.last))}
            />
          )}
          {previewContent && (
            <div
              className={`min-h-[60vh] shrink-0 border-t border-slate-200 lg:min-h-0 lg:min-w-0 lg:flex-1 lg:shrink lg:border-t-0 dark:border-slate-800 ${
                mode === "text" ? "hidden" : ""
              } ${dragging ? "pointer-events-none" : ""}`}
            >
              {previewContent}
            </div>
          )}
        </div>

        {showPanel && (
          <aside ref={panelRef} className="shrink-0 border-t border-slate-200 lg:w-80 lg:overflow-y-auto lg:border-t-0 lg:border-l dark:border-slate-800">
            {sealed && (
              <div className="border-b border-emerald-300 bg-emerald-50 p-3 text-sm dark:border-emerald-800 dark:bg-emerald-950">
                <div className="mb-1 flex items-center gap-2 font-medium text-emerald-800 dark:text-emerald-200">
                  <Check className="size-4" />
                  <span className="flex-1">Round sealed.</span>
                  <button onClick={() => setSealed(null)} aria-label="Close">
                    <X className="size-4" />
                  </button>
                </div>
                {sealedNote?.(sealed)}
              </div>
            )}
            {target && round.data && reviewing && (
              <Composer
                target={target}
                onCancel={() => setTarget(null)}
                onAdd={(feedback) =>
                  run(async () => {
                    const data = await api.add(round.data!.round, {
                      start_line: target.range.start,
                      end_line: target.range.end,
                      scope: target.scope,
                      feedback,
                      quote: target.scope === "blocks" ? undefined : target.quote,
                      region: target.region,
                    });
                    setTarget(null);
                    await refresh(data);
                  })
                }
              />
            )}
            {round.data && (
              <RoundItems
                round={round.data}
                focus={focus}
                onJump={scrollTo}
                onUpdate={(id, feedback) => run(async () => refresh(await api.update(round.data!.round, id, feedback)))}
                onDelete={(item) =>
                  run(async () => {
                    const edit = item.scope === "edit";
                    const ask = edit ? `Take edit ${item.id} back? The text returns to what it was.` : `Delete comment ${item.id}?`;
                    if (!window.confirm(ask)) return;
                    await refresh(await api.remove(round.data!.round, item.id));
                  })
                }
              />
            )}
            <RoundsList rounds={rounds} current={shownRound} onSelect={(id) => setRoundId(id)} />
          </aside>
        )}
      </div>
    </div>
  );
}

/** The agent prompt of a sealed round, copied to the clipboard when possible. */
export function PromptNote({ prompt }: { prompt: string }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    navigator.clipboard?.writeText(prompt).then(
      () => setCopied(true),
      () => setCopied(false), // clipboard needs HTTPS or localhost; the prompt is shown instead
    );
  }, [prompt]);
  return (
    <>
      <p className="mb-1 flex items-center gap-1.5 text-emerald-800 dark:text-emerald-200">
        <ClipboardCopy className="size-4" /> {copied ? "Agent prompt copied." : "Copy the agent prompt:"}
      </p>
      <textarea
        readOnly
        value={prompt}
        rows={5}
        onFocus={(e) => e.currentTarget.select()}
        className="w-full rounded border border-emerald-200 bg-white p-2 font-mono text-xs dark:border-emerald-900 dark:bg-slate-950"
      />
    </>
  );
}

function Composer({ target, onAdd, onCancel }: { target: Target; onAdd: (text: string) => Promise<unknown>; onCancel: () => void }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (!text.trim() || busy) return;
    setBusy(true);
    await onAdd(text);
    setBusy(false);
  };
  return (
    <div className="fixed inset-x-0 bottom-0 z-30 border-t border-accent-300 bg-white p-3 shadow-2xl lg:static lg:shadow-none dark:border-accent-800 dark:bg-slate-950">
      <p className="mb-1 text-xs font-medium text-slate-500">
        {target.region
          ? `Area · ${regionLabel(target.region)}`
          : `${target.scope === "blocks" ? "Whole block" : "Selected text"} · ${rangeLabel(target.range)}`}
      </p>
      <blockquote className="mb-2 max-h-24 overflow-y-auto rounded bg-slate-50 px-2 py-1 font-mono text-xs whitespace-pre-wrap text-slate-600 dark:bg-slate-900 dark:text-slate-400">
        {target.quote || (target.region ? "(no text in this area)" : "")}
      </blockquote>
      <textarea
        autoFocus
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if ((e.ctrlKey || e.metaKey) && e.key === "Enter") void submit();
        }}
        rows={4}
        placeholder="What should change? (Ctrl+Enter adds the comment)"
        className={`${inputClass} w-full`}
      />
      <div className="mt-2 flex justify-end gap-2">
        <button onClick={onCancel} className={`${buttonClass("ghost")}`}>
          Cancel
        </button>
        <button onClick={submit} disabled={!text.trim() || busy} className={`${buttonClass("primary")}`}>
          Add comment
        </button>
      </div>
    </div>
  );
}

function RoundItems(props: {
  round: RoundData;
  focus: string | null;
  onJump: (item: FeedbackItem) => void;
  onUpdate: (id: string, feedback: string) => void;
  onDelete: (item: FeedbackItem) => void;
}) {
  const { round } = props;
  const outdated = new Set(round.outdated ?? []);
  return (
    <section className="p-3">
      <h3 className="mb-2 text-xs font-semibold tracking-wide text-slate-500 uppercase">
        {round.state === "sealed" ? `Sealed round · ${formatTime(round.sealed_at)}` : round.stale ? "Stale draft" : "Draft round"}
      </h3>
      {round.items.length === 0 ? (
        <p className="text-sm text-slate-500">No comments yet.</p>
      ) : (
        <ol className="space-y-3">
          {round.items.map((item) => (
            <li
              key={item.id}
              data-item={item.id}
              className={`rounded-lg border p-2 text-sm ${
                props.focus === item.id ? "border-accent-400 dark:border-accent-700" : "border-slate-200 dark:border-slate-800"
              }`}
            >
              <div className="mb-1 flex items-center gap-2 text-xs text-slate-500">
                <button onClick={() => props.onJump(item)} className="font-semibold text-accent-700 hover:underline dark:text-accent-400">
                  {item.id}
                </button>
                <span className="flex-1">
                  {item.region
                    ? `area · ${regionLabel(item.region)}`
                    : `${item.scope === "edit" ? "your edit" : item.scope === "blocks" ? "block" : "text"} · ${rangeLabel({ start: item.start_line, end: item.end_line })}`}
                </span>
                {outdated.has(item.id) && (
                  <span className="rounded bg-amber-100 px-1 text-amber-800 dark:bg-amber-950 dark:text-amber-300" title="You edited this text after writing the comment">
                    text edited since
                  </span>
                )}
                {round.editable && (
                  <button
                    onClick={() => props.onDelete(item)}
                    className="text-slate-400 hover:text-red-600"
                    aria-label={item.scope === "edit" ? `Undo ${item.id}` : `Delete ${item.id}`}
                    title={item.scope === "edit" ? "Take this edit back" : "Delete this comment"}
                  >
                    {item.scope === "edit" ? <Undo2 className="size-3.5" /> : <Trash2 className="size-3.5" />}
                  </button>
                )}
              </div>
              {item.scope === "edit" ? (
                <>
                  <p className="mb-1 rounded bg-red-50 px-1.5 py-1 text-xs text-red-800 line-through decoration-red-300 dark:bg-red-950/40 dark:text-red-300">
                    {item.quote}
                  </p>
                  <p className="mb-1 rounded bg-emerald-50 px-1.5 py-1 text-xs text-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200">
                    {item.after}
                  </p>
                </>
              ) : (
                item.quote && <p className="mb-1 font-mono text-xs text-slate-400">{shorten(item.quote)}</p>
              )}
              {round.editable ? (
                <EditableFeedback
                  value={item.feedback}
                  optional={item.scope === "edit"}
                  placeholder={item.scope === "edit" ? "Why? (optional – the writer learns from it)" : undefined}
                  onSave={(v) => props.onUpdate(item.id, v)}
                />
              ) : (
                item.feedback && <p className="whitespace-pre-wrap">{item.feedback}</p>
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

/** The pencil beside a text that can be edited, or a lock that says why it cannot. */
function BlockHandle({ at, onEdit }: { at: BlockAt; onEdit: () => void }) {
  const style = { top: at.place.top, left: at.place.left + at.place.width + 6 };
  if (!at.block.field) {
    return (
      <span
        data-edit-ui
        style={style}
        title={at.block.locked ?? "This text cannot be edited here"}
        className="absolute z-10 rounded-md bg-white p-1 text-slate-300 ring-1 ring-slate-200 dark:bg-slate-900 dark:text-slate-600 dark:ring-slate-700"
      >
        <Lock className="size-3.5" />
      </span>
    );
  }
  return (
    <button
      data-edit-ui
      style={style}
      onMouseDown={(e) => e.preventDefault()}
      onClick={onEdit}
      title="Edit this text (kept as feedback for the writer)"
      aria-label="Edit this text"
      className="absolute z-10 rounded-md bg-white p-1 text-slate-400 shadow ring-1 ring-slate-200 hover:text-accent-600 dark:bg-slate-900 dark:ring-slate-700"
    >
      <Pencil className="size-3.5" />
    </button>
  );
}

/** One text of the document as a field, on top of where it is shown. */
function BlockEditor({ at, onSave, onCancel }: { at: BlockAt; onSave: (text: string, note: string) => Promise<unknown>; onCancel: () => void }) {
  const [text, setText] = useState(at.block.text ?? "");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (!text.trim() || busy) return;
    setBusy(true);
    await onSave(text, note);
    setBusy(false);
  };
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void submit();
    }
  };
  return (
    <div
      data-edit-ui
      style={{ top: at.place.top - 6, left: Math.max(0, at.place.left - 8), width: at.place.width + 16 }}
      className="absolute z-30 rounded-lg bg-white p-2 shadow-xl ring-1 ring-accent-300 dark:bg-slate-900 dark:ring-accent-800"
      onMouseUp={(e) => e.stopPropagation()}
    >
      <textarea
        autoFocus
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={onKey}
        onFocus={(e) => e.currentTarget.setSelectionRange(e.currentTarget.value.length, e.currentTarget.value.length)}
        style={{ minHeight: Math.max(40, at.place.height + 12) }}
        aria-label="New text"
        className={`${inputClass} w-full resize-y text-base leading-relaxed`}
      />
      <div className="mt-1.5 flex flex-wrap items-center gap-2">
        <input
          value={note}
          onChange={(e) => setNote(e.target.value)}
          onKeyDown={onKey}
          placeholder="Why? (optional – the writer learns from it)"
          aria-label="Reason"
          className={`${inputClass} min-w-40 flex-1 py-1 text-xs`}
        />
        <button onClick={onCancel} className={buttonClass("ghost", "sm")}>
          Cancel
        </button>
        <button onClick={submit} disabled={!text.trim() || busy} className={buttonClass("primary", "sm")}>
          <Check className="size-3.5" /> Save
        </button>
      </div>
      <p className="mt-1 text-[11px] text-slate-400">Enter saves · Esc cancels · the PDF updates when you refresh it</p>
    </div>
  );
}

function EditableFeedback(props: { value: string; onSave: (v: string) => void; optional?: boolean; placeholder?: string }) {
  const { value, onSave, optional = false, placeholder } = props;
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  return (
    <textarea
      value={text}
      placeholder={placeholder}
      onChange={(e) => setText(e.target.value)}
      onBlur={() => {
        if ((text.trim() || optional) && text !== value) onSave(text);
        else setText(value);
      }}
      rows={Math.min(8, Math.max(optional && !text ? 1 : 2, text.split("\n").length))}
      className="w-full rounded border border-transparent bg-transparent px-1 py-0.5 hover:border-slate-200 focus:border-accent-500 focus:outline-none dark:hover:border-slate-700"
    />
  );
}

function RoundsList({ rounds, current, onSelect }: { rounds: RoundInfo[]; current: string | null; onSelect: (id: string) => void }) {
  if (rounds.length === 0) return null;
  return (
    <section className="border-t border-slate-200 p-3 dark:border-slate-800">
      <h3 className="mb-2 flex items-center gap-1.5 text-xs font-semibold tracking-wide text-slate-500 uppercase">
        <History className="size-3.5" /> Rounds
      </h3>
      <ul className="space-y-1 text-sm">
        {rounds.map((r) => (
          <li key={r.round}>
            <button
              onClick={() => onSelect(r.round)}
              className={`w-full rounded px-2 py-1 text-left hover:bg-slate-100 dark:hover:bg-slate-800 ${r.round === current ? "bg-slate-100 dark:bg-slate-800" : ""}`}
            >
              <span className="font-medium">{r.state === "sealed" ? "Sealed" : r.stale ? "Stale draft" : "Draft"}</span>
              <span className="ml-2 text-xs text-slate-400">
                {formatTime(r.sealed_at ?? r.created_at)} · {plural(r.items, "comment")}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
