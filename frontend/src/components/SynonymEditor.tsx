import { useState } from "react";
import { useSetSynonyms } from "../api/queries.ts";
import { MAX_SYNONYM_LENGTH, synonymErrorMessage } from "../lib/synonyms.ts";

type Variant = "page" | "session";

interface VariantStyle {
  container: string;
  chip: string;
  form: string;
  input: string;
  button: string;
  error: string;
}

const STYLE: Record<Variant, VariantStyle> = {
  page: {
    container: "contents",
    chip: "inline-flex items-center gap-1 rounded-full bg-white/5 py-0.5 pr-1 pl-2.5 text-xs text-slate-200",
    form: "mt-3 flex items-center gap-2",
    input:
      "min-w-0 flex-1 rounded-lg bg-slate-950/60 px-3 py-1.5 text-sm text-slate-100 ring-1 ring-white/10 outline-none placeholder:text-slate-600 focus:ring-accent-500",
    button: "px-3 py-1.5 text-sm",
    error: "mt-2 text-sm",
  },
  session: {
    container: "flex w-full flex-col items-center gap-2",
    chip: "inline-flex items-center gap-1 rounded-full bg-white/15 py-0.5 pr-1 pl-2 text-[11px] text-white ring-1 ring-white/20",
    form: "flex w-full items-center gap-2",
    input:
      "min-w-0 flex-1 rounded-lg bg-white/10 px-2.5 py-1 text-sm text-white ring-1 ring-white/20 outline-none placeholder:text-white/50 focus:ring-accent-400",
    button: "px-2.5 py-1 text-xs",
    error: "text-[11px]",
  },
};

/**
 * The one synonym editor: the current list as removable chips plus an inline
 * add input — Enter saves, Esc cancels the draft, a blank entry is ignored —
 * wired to the set-synonyms mutation. The `page` variant is the study-item
 * page's panel body; the `session` variant is the compact revealed-phase row in
 * the quiz, where `onChange` mirrors the saved list into the session's local
 * synonym state so the band updates without refetching the frozen session.
 */
export function SynonymEditor({
  id,
  synonyms,
  onChange,
  variant = "page",
  label,
}: {
  id: number;
  synonyms: string[];
  onChange?: (next: string[]) => void;
  variant?: Variant;
  label: string;
}) {
  const mutation = useSetSynonyms();
  const [draft, setDraft] = useState("");
  const style = STYLE[variant];

  const save = (next: string[]) =>
    mutation.mutate(
      { id, synonyms: next },
      {
        onSuccess: (item) => {
          setDraft("");
          onChange?.(item.synonyms);
        },
      },
    );

  const add = () => {
    const value = draft.trim();
    if (!value) return;
    save([...synonyms, value]);
  };

  const remove = (synonym: string) => save(synonyms.filter((value) => value !== synonym));

  return (
    <fieldset aria-label={label} className={style.container}>
      {synonyms.length > 0 && (
        <ul className="flex flex-wrap gap-1.5">
          {synonyms.map((synonym) => (
            <li key={synonym} className={style.chip}>
              <span>{synonym}</span>
              <button
                type="button"
                aria-label={`Remover sinônimo ${synonym}`}
                disabled={mutation.isPending}
                onClick={() => remove(synonym)}
                className="rounded-full px-1 text-slate-400 transition-colors hover:text-rose-400 disabled:opacity-40"
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      )}

      <form
        className={style.form}
        onSubmit={(event) => {
          event.preventDefault();
          add();
        }}
      >
        <input
          aria-label="Novo sinônimo"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              event.preventDefault();
              setDraft("");
              event.currentTarget.blur();
            }
          }}
          placeholder="Adicionar sinônimo"
          maxLength={MAX_SYNONYM_LENGTH}
          className={style.input}
        />
        <button
          type="submit"
          disabled={mutation.isPending || !draft.trim()}
          className={`rounded-lg bg-accent-600 font-medium text-white transition-colors hover:bg-accent-500 disabled:opacity-40 ${style.button}`}
        >
          Adicionar
        </button>
      </form>

      {mutation.error ? (
        <p role="alert" className={`text-rose-400 ${style.error}`}>
          {synonymErrorMessage(mutation.error)}
        </p>
      ) : null}
    </fieldset>
  );
}
