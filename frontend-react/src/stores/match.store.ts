// Match Store - Global match state
// Migrated from Angular App component match handling

import { create } from 'zustand';
import type { MatchFound, DraftState } from '@/shared/types';

type MatchPhase = 'idle' | 'match_found' | 'accepting' | 'draft' | 'in_game' | 'post_game';

interface MatchState {
    // State
    phase: MatchPhase;
    currentMatch: MatchFound | null;
    draftState: DraftState | null;
    acceptanceTimer: number;
    acceptedPlayers: Set<number>;
    declinedPlayers: Set<number>;

    // Modals visibility
    showMatchFound: boolean;
    showDraft: boolean;
    showGameInProgress: boolean;
    showWinnerVote: boolean;

    // Actions
    setPhase: (phase: MatchPhase) => void;
    setMatchFound: (match: MatchFound) => void;
    updateAcceptanceTimer: (seconds: number) => void;
    playerAccepted: (playerId: number) => void;
    playerDeclined: (playerId: number) => void;

    // Draft actions
    setDraftState: (state: DraftState) => void;
    updateDraftTimer: (seconds: number) => void;

    // Modal actions
    openMatchFound: () => void;
    closeMatchFound: () => void;
    openDraft: () => void;
    closeDraft: () => void;
    openGameInProgress: () => void;
    closeGameInProgress: () => void;
    openWinnerVote: () => void;
    closeWinnerVote: () => void;

    // Reset
    reset: () => void;
}

const initialState = {
    phase: 'idle' as MatchPhase,
    currentMatch: null,
    draftState: null,
    acceptanceTimer: 0,
    acceptedPlayers: new Set<number>(),
    declinedPlayers: new Set<number>(),
    showMatchFound: false,
    showDraft: false,
    showGameInProgress: false,
    showWinnerVote: false,
};

export const useMatchStore = create<MatchState>((set, get) => ({
    ...initialState,

    setPhase: (phase) => set({ phase }),

    setMatchFound: (match) => {
        set({
            currentMatch: match,
            phase: 'match_found',
            showMatchFound: true,
            acceptedPlayers: new Set(),
            declinedPlayers: new Set(),
            acceptanceTimer: match.timeoutSeconds ?? 30,
        });
    },

    updateAcceptanceTimer: (seconds) => set({ acceptanceTimer: seconds }),

    playerAccepted: (playerId) => {
        const { acceptedPlayers } = get();
        const newSet = new Set(acceptedPlayers);
        newSet.add(playerId);
        set({ acceptedPlayers: newSet });
    },

    playerDeclined: (playerId) => {
        const { declinedPlayers } = get();
        const newSet = new Set(declinedPlayers);
        newSet.add(playerId);
        set({ declinedPlayers: newSet });
    },

    setDraftState: (draftState) => {
        set({
            draftState,
            phase: 'draft',
            showMatchFound: false,
            showDraft: true,
        });
    },

    updateDraftTimer: (seconds) => {
        const { draftState } = get();
        if (draftState) {
            set({
                draftState: { ...draftState, timeRemaining: seconds },
            });
        }
    },

    openMatchFound: () => set({ showMatchFound: true }),
    closeMatchFound: () => set({ showMatchFound: false }),

    openDraft: () => set({ showDraft: true }),
    closeDraft: () => set({ showDraft: false }),

    openGameInProgress: () => set({
        showGameInProgress: true,
        showDraft: false,
        showMatchFound: false,
        phase: 'in_game',
    }),
    closeGameInProgress: () => set({ showGameInProgress: false }),

    openWinnerVote: () => set({
        showWinnerVote: true,
        phase: 'post_game',
    }),
    closeWinnerVote: () => set({ showWinnerVote: false }),

    reset: () => set({
        ...initialState,
        acceptedPlayers: new Set(),
        declinedPlayers: new Set(),
    }),
}));

// Selectors
export const selectPhase = (state: MatchState) => state.phase;
export const selectCurrentMatch = (state: MatchState) => state.currentMatch;
export const selectDraftState = (state: MatchState) => state.draftState;
export const selectAcceptanceTimer = (state: MatchState) => state.acceptanceTimer;
export const selectAcceptedCount = (state: MatchState) => state.acceptedPlayers.size;
export const selectDeclinedCount = (state: MatchState) => state.declinedPlayers.size;

// Modal selectors
export const selectShowMatchFound = (state: MatchState) => state.showMatchFound;
export const selectShowDraft = (state: MatchState) => state.showDraft;
export const selectShowGameInProgress = (state: MatchState) => state.showGameInProgress;
export const selectShowWinnerVote = (state: MatchState) => state.showWinnerVote;

// Computed selectors
export const selectIsInMatch = (state: MatchState) =>
    state.phase !== 'idle' && state.currentMatch !== null;
export const selectTotalPlayers = (state: MatchState) =>
    state.currentMatch?.totalPlayers ?? 10;
