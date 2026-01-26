// Queue Store - Global queue state
// Migrated from Angular QueueStateService

import { create } from 'zustand';
import { api } from '@/shared/services/api';
import type { QueueStatus, QueuePreferences, QueueActivity } from '@/shared/types';

interface QueueState {
    // State
    isInQueue: boolean;
    queueStatus: QueueStatus | null;
    preferences: QueuePreferences | null;
    queueTimer: number;
    showLaneSelector: boolean;
    recentActivities: QueueActivity[];

    // Actions
    setInQueue: (inQueue: boolean) => void;
    setQueueStatus: (status: QueueStatus) => void;
    setPreferences: (prefs: QueuePreferences) => void;
    updateTimer: (seconds: number) => void;
    incrementTimer: () => void;
    setShowLaneSelector: (show: boolean) => void;
    addActivity: (activity: Omit<QueueActivity, 'id'>) => void;
    clearActivities: () => void;
    joinQueue: (prefs: QueuePreferences) => Promise<void>;
    leaveQueue: () => Promise<void>;
    reset: () => void;
}

const initialState = {
    isInQueue: false,
    queueStatus: null,
    preferences: null,
    queueTimer: 0,
    showLaneSelector: false,
    recentActivities: [],
};

export const useQueueStore = create<QueueState>((set) => ({
    ...initialState,

    setInQueue: (inQueue) => {
        set({ isInQueue: inQueue });
        if (!inQueue) {
            set({ queueTimer: 0, preferences: null });
        }
    },

    setQueueStatus: (status) => {
        set({ queueStatus: status });

        // Verificar se o jogador atual está na fila
        if (status.isCurrentPlayerInQueue !== undefined) {
            set({ isInQueue: status.isCurrentPlayerInQueue });
        }
    },

    setPreferences: (prefs) => set({ preferences: prefs }),

    updateTimer: (seconds) => set({ queueTimer: seconds }),

    incrementTimer: () => set((state) => ({ queueTimer: state.queueTimer + 1 })),

    setShowLaneSelector: (show) => set({ showLaneSelector: show }),

    addActivity: (activity) => {
        const newActivity: QueueActivity = {
            ...activity,
            id: crypto.randomUUID(),
        };
        set((state) => ({
            recentActivities: [newActivity, ...state.recentActivities].slice(0, 50),
        }));
    },

    clearActivities: () => set({ recentActivities: [] }),

    joinQueue: async (prefs) => {
        try {
            // Optimistic update
            set({ isInQueue: true, preferences: prefs });

            // API Call
            await api.post('/queue/join', prefs);

            // Note: Actual status update comes from WebSocket
        } catch (error) {
            console.error('Failed to join queue', error);
            // Revert optimistic update
            set({ isInQueue: false, preferences: null });
        }
    },

    leaveQueue: async () => {
        try {
            // Optimistic update
            set({ isInQueue: false, preferences: null, queueTimer: 0 });

            // API Call
            await api.post('/queue/leave');
        } catch (error) {
            console.error('Failed to leave queue', error);
            // Revert logic could be complex here, usually we just retry or fetch status
        }
    },

    reset: () => set(initialState),
}));

// Selectors
export const selectIsInQueue = (state: QueueState) => state.isInQueue;
export const selectQueueStatus = (state: QueueState) => state.queueStatus;
export const selectQueueTimer = (state: QueueState) => state.queueTimer;
export const selectPreferences = (state: QueueState) => state.preferences;
export const selectPlayersInQueue = (state: QueueState) =>
    state.queueStatus?.playersInQueueList ?? [];
export const selectRecentActivities = (state: QueueState) => state.recentActivities;

// Computed selectors
export const selectPlayersCount = (state: QueueState) =>
    state.queueStatus?.playersInQueue ?? 0;
export const selectIsQueueActive = (state: QueueState) =>
    state.queueStatus?.isActive ?? false;
