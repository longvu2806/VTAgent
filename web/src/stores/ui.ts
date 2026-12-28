// Interface state shared across panels: the source being read.
import { create } from "zustand";

/** A passage the source panel can show: a citation of an answer. */
export interface SourceRef {
  label: string; // "S1"
  chunkId: string;
}

interface UiState {
  /** Passages of the answer being read, and the one shown in the source panel. */
  sources: SourceRef[];
  activeLabel: string | null;
  openSource: (sources: SourceRef[], label: string) => void;
  closeSource: () => void;
}

export const useUi = create<UiState>((set) => ({
  sources: [],
  activeLabel: null,
  openSource: (sources, label) => set({ sources, activeLabel: label }),
  closeSource: () => set({ activeLabel: null }),
}));
