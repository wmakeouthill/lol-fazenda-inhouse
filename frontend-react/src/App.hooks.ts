// App Component Hooks
// Migrated from Angular App component logic

import { useState, useCallback } from 'react';
import { useAuthStore } from '@/stores/auth.store';
import { useQueueStore } from '@/stores/queue.store';
import { useMatchStore } from '@/stores/match.store';
import { useDiscordStore } from '@/stores/discord.store';

export type ViewType = 'dashboard' | 'queue' | 'history' | 'leaderboard' | 'settings';

interface UseAppReturn {
    // State
    currentView: ViewType;

    // Computed
    isElectron: boolean;
    isConnected: boolean;
    isInQueue: boolean;
    status: {
        backend: boolean;
        discord: boolean;
        lcu: boolean;
    };

    // Handlers
    setView: (view: ViewType) => void;

    // Modal states
    modals: {
        matchFound: boolean;
        draft: boolean;
        gameInProgress: boolean;
        winnerVote: boolean;
    };
}

export function useApp(): UseAppReturn {
    const [currentView, setCurrentView] = useState<ViewType>('dashboard');

    // Auth state
    const isElectron = useAuthStore((s) => s.isElectron);
    const isConnected = useAuthStore((s) => s.isConnected);

    // Queue state
    const isInQueue = useQueueStore((s) => s.isInQueue);

    // Match state (modals)
    const showMatchFound = useMatchStore((s) => s.showMatchFound);
    const showDraft = useMatchStore((s) => s.showDraft);
    const showGameInProgress = useMatchStore((s) => s.showGameInProgress);
    const showWinnerVote = useMatchStore((s) => s.showWinnerVote);

    const setView = useCallback((view: ViewType) => {
        setCurrentView(view);
    }, []);

    // Status flags
    const backendConnected = useAuthStore((s) => s.isConnected);
    const lcuStatus = useAuthStore((s) => s.lcuStatus);
    const discordConnected = useDiscordStore((s) => s.isConnected);

    return {
        currentView,
        isElectron,
        isConnected: backendConnected, // Legacy support
        isInQueue,
        status: {
            backend: backendConnected,
            discord: discordConnected,
            lcu: lcuStatus?.isConnected ?? false
        },
        setView,
        modals: {
            matchFound: showMatchFound,
            draft: showDraft,
            gameInProgress: showGameInProgress,
            winnerVote: showWinnerVote,
        },
    };
}
