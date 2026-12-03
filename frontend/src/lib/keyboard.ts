/**
 * Whether a key event landed in a text field. Global shortcuts — the stroke
 * player's WASD stepping and the quiz's grade/advance keys — must leave typing
 * alone, so both call this one predicate.
 */
export function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.tagName === "INPUT" || target.tagName === "TEXTAREA") return true;
  if (target.isContentEditable) return true;
  const editable = target.closest("[contenteditable]");
  return editable !== null && editable.getAttribute("contenteditable") !== "false";
}
