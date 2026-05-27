export const TAG_SHORTCUTS_STORAGE_KEY = "gallery.tag.shortcuts.v1";
export const MODAL_SHORTCUTS_STORAGE_KEY = "gallery.modal.shortcuts.v1";

export interface TagShortcutBinding {
  key: string;
  tag_name: string;
}

export type ModalShortcutAction =
  | "navigate_next"
  | "navigate_prev"
  | "toggle_shuffle"
  | "toggle_mute"
  | "toggle_auto_advance"
  | "toggle_fullscreen"
  | "set_preference_liked"
  | "set_preference_favorite"
  | "set_preference_disliked"
  | "seek_seconds"
  | "seek_total_percent"
  | "seek_remaining_percent";

export interface ModalShortcutBinding {
  key: string;
  action: ModalShortcutAction;
  amount?: number;
}

export interface ModalShortcutActionDefinition {
  value: ModalShortcutAction;
  label: string;
  description: string;
  amountMode?: "seconds" | "percent";
  amountStep?: number;
  defaultAmount?: number;
}

export const MODAL_SHORTCUT_ACTIONS: ModalShortcutActionDefinition[] = [
  {
    value: "navigate_prev",
    label: "Navigate previous",
    description: "Move to the previous item in the modal.",
  },
  {
    value: "navigate_next",
    label: "Navigate next",
    description: "Move to the next item in the modal.",
  },
  {
    value: "seek_seconds",
    label: "Seek by seconds",
    description: "Seek the current media by a fixed number of seconds.",
    amountMode: "seconds",
    amountStep: 1,
    defaultAmount: 5,
  },
  {
    value: "seek_total_percent",
    label: "Seek by total percent",
    description: "Seek the video by a percentage of the total duration.",
    amountMode: "percent",
    amountStep: 5,
    defaultAmount: 20,
  },
  {
    value: "seek_remaining_percent",
    label: "Seek by remaining percent",
    description: "Seek the video by a percentage of the remaining time.",
    amountMode: "percent",
    amountStep: 5,
    defaultAmount: 80,
  },
  {
    value: "toggle_shuffle",
    label: "Toggle shuffle",
    description: "Enable or disable gallery shuffle.",
  },
  {
    value: "toggle_mute",
    label: "Toggle mute",
    description: "Mute or unmute the current media.",
  },
  {
    value: "toggle_auto_advance",
    label: "Toggle auto-advance",
    description: "Enable or disable automatic modal advance.",
  },
  {
    value: "toggle_fullscreen",
    label: "Toggle fullscreen",
    description: "Enter or exit fullscreen for the modal.",
  },
  {
    value: "set_preference_liked",
    label: "Mark liked",
    description: "Set the current item preference to liked.",
  },
  {
    value: "set_preference_favorite",
    label: "Mark favorite",
    description: "Set the current item preference to favorite.",
  },
  {
    value: "set_preference_disliked",
    label: "Mark disliked",
    description: "Set the current item preference to disliked.",
  },
];

export const DEFAULT_MODAL_SHORTCUTS: ModalShortcutBinding[] = [
  { key: "q", action: "seek_seconds", amount: -5 },
  { key: "w", action: "seek_seconds", amount: 5 },
  { key: "a", action: "seek_total_percent", amount: -20 },
  { key: "s", action: "seek_total_percent", amount: 20 },
  { key: "z", action: "seek_total_percent", amount: -80 },
  { key: "x", action: "seek_remaining_percent", amount: 80 },
  { key: "n", action: "toggle_shuffle" },
  { key: "m", action: "toggle_mute" },
  { key: "c", action: "set_preference_liked" },
  { key: "f", action: "set_preference_favorite" },
  { key: "d", action: "set_preference_disliked" },
];

const MODAL_SHORTCUT_ACTION_MAP = new Map(
  MODAL_SHORTCUT_ACTIONS.map((definition) => [definition.value, definition]),
);

export function normaliseShortcutKey(value: string): string {
  return value.trim().slice(0, 1).toLowerCase();
}

export function getModalShortcutActionDefinition(
  action: ModalShortcutAction,
): ModalShortcutActionDefinition | undefined {
  return MODAL_SHORTCUT_ACTION_MAP.get(action);
}

export function modalShortcutActionRequiresAmount(action: ModalShortcutAction): boolean {
  return Boolean(getModalShortcutActionDefinition(action)?.amountMode);
}

function sanitiseTagShortcutEntry(entry: unknown): TagShortcutBinding | null {
  const key = normaliseShortcutKey(String((entry as { key?: unknown } | null)?.key ?? ""));
  const tagName = String((entry as { tag_name?: unknown } | null)?.tag_name ?? "").trim();
  if (!key || !tagName) return null;
  return { key, tag_name: tagName };
}

function sanitiseModalShortcutEntry(entry: unknown): ModalShortcutBinding | null {
  const key = normaliseShortcutKey(String((entry as { key?: unknown } | null)?.key ?? ""));
  const action = String((entry as { action?: unknown } | null)?.action ?? "") as ModalShortcutAction;
  const definition = getModalShortcutActionDefinition(action);
  if (!key || !definition) return null;

  if (!definition.amountMode) {
    return { key, action };
  }

  const amount = Number((entry as { amount?: unknown } | null)?.amount);
  const fallbackAmount = definition.defaultAmount ?? 0;
  return {
    key,
    action,
    amount: Number.isFinite(amount) ? amount : fallbackAmount,
  };
}

export function loadTagShortcuts(): TagShortcutBinding[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(TAG_SHORTCUTS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .map((entry) => sanitiseTagShortcutEntry(entry))
      .filter((entry): entry is TagShortcutBinding => entry != null);
  } catch {
    return [];
  }
}

export function loadModalShortcuts(): ModalShortcutBinding[] {
  if (typeof window === "undefined") return DEFAULT_MODAL_SHORTCUTS;
  try {
    const raw = window.localStorage.getItem(MODAL_SHORTCUTS_STORAGE_KEY);
    if (!raw) return DEFAULT_MODAL_SHORTCUTS;
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return DEFAULT_MODAL_SHORTCUTS;
    return parsed
      .map((entry) => sanitiseModalShortcutEntry(entry))
      .filter((entry): entry is ModalShortcutBinding => entry != null);
  } catch {
    return DEFAULT_MODAL_SHORTCUTS;
  }
}
