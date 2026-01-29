// Auth Store - Global authentication state
// Migrated from Angular CurrentSummonerService

import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type { Player, LCUStatus } from '@/shared/types';

interface AuthState {
    // State
    currentPlayer: Player | null;
    summonerName: string | null;
    isConnected: boolean;
    isElectron: boolean;
    lcuStatus: LCUStatus | null;

    // Actions
    setCurrentPlayer: (player: Player | null) => void;
    setSummonerName: (name: string | null) => void;
    setConnected: (connected: boolean) => void;
    setLCUStatus: (status: LCUStatus | null) => void;
    updatePlayerMMR: (mmr: number) => void;
    updatePlayerLP: (lp: number) => void;
    reset: () => void;
}

const initialState = {
    currentPlayer: null,
    summonerName: null,
    isConnected: false,
    isElectron: typeof globalThis.window !== 'undefined' && !!(globalThis.window as Window & { electronAPI?: unknown }).electronAPI,
    lcuStatus: null,
};

export const useAuthStore = create<AuthState>()(
    persist(
        (set, get) => ({
            ...initialState,

            setCurrentPlayer: (player) => {
                set({ currentPlayer: player });
                if (player?.summonerName) {
                    set({ summonerName: player.summonerName });
                    localStorage.setItem('summonerName', player.summonerName);
                }
            },

            setSummonerName: (name) => {
                set({ summonerName: name });
                if (name) {
                    localStorage.setItem('summonerName', name);
                } else {
                    localStorage.removeItem('summonerName');
                }
            },

            setConnected: (connected) => set({ isConnected: connected }),

            setLCUStatus: (status) => {
                set({
                    lcuStatus: status,
                    isConnected: status?.isConnected ?? false,
                });
            },

            updatePlayerMMR: (mmr) => {
                const { currentPlayer } = get();
                if (currentPlayer) {
                    set({
                        currentPlayer: {
                            ...currentPlayer,
                            currentMMR: mmr,
                            mmr: mmr,
                        }
                    });
                }
            },

            updatePlayerLP: (lp) => {
                const { currentPlayer } = get();
                if (currentPlayer) {
                    set({
                        currentPlayer: {
                            ...currentPlayer,
                            customLp: lp,
                        }
                    });
                }
            },

            reset: () => {
                localStorage.removeItem('summonerName');
                set(initialState);
            },
        }),
        {
            name: 'auth-storage',
            partialize: (state) => ({
                summonerName: state.summonerName,
                currentPlayer: state.currentPlayer,
            }),
        }
    )
);

// Selectors
export const selectCurrentPlayer = (state: AuthState) => state.currentPlayer;
export const selectSummonerName = (state: AuthState) => state.summonerName;
export const selectIsConnected = (state: AuthState) => state.isConnected;
export const selectIsElectron = (state: AuthState) => state.isElectron;
export const selectLCUStatus = (state: AuthState) => state.lcuStatus;
