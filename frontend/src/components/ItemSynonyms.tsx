import type { StudyItem } from "../api/types.ts";
import { Panel } from "./Panel.tsx";
import { SynonymEditor } from "./SynonymEditor.tsx";

/**
 * The study-item page's synonym manager: the full list as removable chips plus an
 * add input, and an empty-state prompt when the item has none. Add and remove both
 * send the desired whole list to the set-synonyms endpoint, which seeds the
 * single-item cache so this panel re-renders from the server's normalised list.
 */
export function ItemSynonyms({ item }: { item: StudyItem }) {
  return (
    <Panel title="Sinônimos">
      {item.synonyms.length === 0 ? (
        <p className="text-sm text-slate-500">
          Nenhum sinônimo ainda. Adicione o primeiro para lembrar o significado com suas palavras.
        </p>
      ) : null}

      <SynonymEditor id={item.id} synonyms={item.synonyms} label="Sinônimos do item" />
    </Panel>
  );
}
