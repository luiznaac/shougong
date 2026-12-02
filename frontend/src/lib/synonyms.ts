import { ApiError } from "../api/client.ts";

/** Mirrors the backend study-item synonym caps (usecase/study/model.py). */
export const MAX_SYNONYMS = 50;
export const MAX_SYNONYM_LENGTH = 60;

/** Learner-facing copy for a failed synonym write. */
export function synonymErrorMessage(error: unknown): string {
  if (error instanceof ApiError && error.status === 422) {
    return `Sinônimos: até ${MAX_SYNONYMS} itens de ${MAX_SYNONYM_LENGTH} caracteres cada.`;
  }
  return "Não foi possível salvar os sinônimos. Tente novamente.";
}
