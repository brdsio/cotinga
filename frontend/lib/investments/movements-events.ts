/**
 * Fired after a movement is recorded, edited or deleted. The menu shows
 * "Evolução", "Imposto de renda" and "Encerrados" depending on what exists, and
 * these operations happen in dialogs that do not change the URL.
 */
export const MOVEMENTS_CHANGED = "cotinga:movements"

export function notifyMovementsChanged() {
  window.dispatchEvent(new Event(MOVEMENTS_CHANGED))
}
