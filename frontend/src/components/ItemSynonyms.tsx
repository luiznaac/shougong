import { useState } from "react";
import { useSetSynonyms } from "../api/queries.ts";
import type { StudyItem } from "../api/types.ts";
import { MAX_SYNONYM_LENGTH, synonymErrorMessage } from "../lib/synonyms.ts";
import { Panel } from "./Panel.tsx";

const CHIP =
  "inline-flex items-center gap-1 rounded-full bg-white/5 py-0.5 pr-1 pl-2.5 text-xs text-slate-200";

/**
 * The study-item page's synonym manager: the full list as removable chips plus an
 * add input, and an empty-state prompt when the item has none. Add and remove both
 * send the desired whole list to the set-synonyms endpoint.
 */
export function ItemSynonyms({ item }: { item: StudyItem }) {
  const mutation = useSetSynonyms();
  const [draft, setDraft] = useState("");

  const save = (synonyms: string[], onSaved?: () => void) =>
    mutation.mutate({ id: item.id, synonyms }, { onSuccess: () => onSaved?.() });

  const add = () => {
    const value = draft.trim();
    if (!value) return;
    save([...item.synonyms, value], () => setDraft(""));
  };

  const remove = (synonym: string) => {
    save(item.synonyms.filter((value) => value !== synonym));
  };

  return (
    <Panel title="Sinônimos">
      {item.synonyms.length === 0 ? (
        <p className="text-sm text-slate-500">
          Nenhum sinônimo ainda. Adicione o primeiro para lembrar o significado com suas palavras.
        </p>
      ) : (
        <ul className="flex flex-wrap gap-1.5">
          {item.synonyms.map((synonym) => (
            <li key={synonym} className={CHIP}>
              <span>{synonym}</span>
              <button
                type="button"
                aria-label={`Remover sinônimo ${synonym}`}
                disabled={mutation.isPending}
                onClick={() => remove(synonym)}
                className="rounded-full px-1 text-slate-500 transition-colors hover:text-rose-400 disabled:opacity-40"
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      )}

      <form
        className="mt-3 flex items-center gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          add();
        }}
      >
        <input
          aria-label="Novo sinônimo"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          placeholder="Adicionar sinônimo"
          maxLength={MAX_SYNONYM_LENGTH}
          className="min-w-0 flex-1 rounded-lg bg-slate-950/60 px-3 py-1.5 text-sm text-slate-100 ring-1 ring-white/10 outline-none placeholder:text-slate-600 focus:ring-accent-500"
        />
        <button
          type="submit"
          disabled={mutation.isPending || !draft.trim()}
          className="rounded-lg bg-accent-600 px-3 py-1.5 text-sm font-medium text-white transition-colors hover:bg-accent-500 disabled:opacity-40"
        >
          Adicionar
        </button>
      </form>

      {mutation.error ? (
        <p role="alert" className="mt-2 text-sm text-rose-400">
          {synonymErrorMessage(mutation.error)}
        </p>
      ) : null}
    </Panel>
  );
}
