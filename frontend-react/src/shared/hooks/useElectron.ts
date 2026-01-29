// useElectron Hook - Electron IPC event handling
// Migrated from Angular ElectronEventsService

import { useEffect, useCallback, useRef } from 'react';
import { useAuthStore } from '@/stores/auth.store';
import { useQueueStore } from '@/stores/queue.store';
import { useMatchStore } from '@/stores/match.store';
import { useNotificationStore } from '@/stores/notification.store';
import { isElectron } from '@/shared/services/api';
import type {
    Player,
    MatchFound,
    DraftState,
    QueueStatus,
} from '@/shared/types';

interface UseElectronReturn {
    isElectron: boolean;
    setupListeners: () => void;
    cleanup: () => void;
    // Game Actions
    acceptMatch: (matchData: unknown) => Promise<boolean>;
    declineMatch: (matchData: unknown) => Promise<boolean>;
    joinQueue: (queueData: unknown) => Promise<boolean>;
    leaveQueue: (queueData: unknown) => Promise<boolean>;
    pickChampion: (pickData: unknown) => Promise<boolean>;
    banChampion: (banData: unknown) => Promise<boolean>;
    confirmDraft: (draftData: unknown) => Promise<boolean>;
    voteWinner: (voteData: unknown) => Promise<boolean>;
}

export function useElectron(): UseElectronReturn {
    const isElectronEnv = isElectron();
    const listenersSetup = useRef(false);

    // Auth store actions
    const setCurrentPlayer = useAuthStore((s) => s.setCurrentPlayer);
    const setConnected = useAuthStore((s) => s.setConnected);
    const setLCUStatus = useAuthStore((s) => s.setLCUStatus);
    const setSummonerName = useAuthStore((s) => s.setSummonerName);

    // Queue store actions
    const setQueueStatus = useQueueStore((s) => s.setQueueStatus);
    const setInQueue = useQueueStore((s) => s.setInQueue);

    // Match store actions
    const setMatchFound = useMatchStore((s) => s.setMatchFound);
    const updateAcceptanceTimer = useMatchStore((s) => s.updateAcceptanceTimer);
    const playerAccepted = useMatchStore((s) => s.playerAccepted);
    const playerDeclined = useMatchStore((s) => s.playerDeclined);
    const setDraftState = useMatchStore((s) => s.setDraftState);
    const updateDraftTimer = useMatchStore((s) => s.updateDraftTimer);
    const openGameInProgress = useMatchStore((s) => s.openGameInProgress);
    const openWinnerVote = useMatchStore((s) => s.openWinnerVote);
    const resetMatch = useMatchStore((s) => s.reset);

    // Notification actions
    const { success, warning, info } = useNotificationStore();

    const setupListeners = useCallback(() => {
        if (!isElectronEnv || !globalThis.window.electronAPI || listenersSetup.current) {
            return;
        }

        listenersSetup.current = true;
        console.log('[useElectron] Setting up Electron event listeners');

        const api = globalThis.window.electronAPI;

        // LCU Status Events
        api.onLCUStatus((data) => {
            console.log('[useElectron] LCU Status:', data);
            setConnected(data.isConnected);
            setLCUStatus({
                isConnected: data.isConnected,
                summoner: data.summoner,
                gameflowPhase: data.gameflowPhase,
            });
        });

        api.onLCUConnected((summoner) => {
            console.log('[useElectron] LCU Connected:', summoner);
            setConnected(true);
            setSummonerName(summoner.displayName || summoner.gameName);

            // Criar player a partir do summoner
            const player: Player = {
                id: summoner.summonerId,
                summonerName: summoner.displayName || summoner.gameName,
                displayName: `${summoner.gameName}#${summoner.tagLine}`,
                gameName: summoner.gameName,
                tagLine: summoner.tagLine,
                puuid: summoner.puuid,
                summonerId: String(summoner.summonerId),
                profileIconId: summoner.profileIconId,
                summonerLevel: summoner.summonerLevel,
                currentMMR: 1000, // Default, será atualizado pelo backend
                region: 'BR1',
            };
            setCurrentPlayer(player);

            success('LCU Conectado', `Bem-vindo, ${summoner.gameName}!`);
        });

        api.onLCUDisconnected(() => {
            console.log('[useElectron] LCU Disconnected');
            setConnected(false);
            setCurrentPlayer(null);
            warning('LCU Desconectado', 'League of Legends foi fechado');
        });

        // Queue Events
        api.onQueueUpdate((data) => {
            console.log('[useElectron] Queue Update:', data);
            setQueueStatus(data as QueueStatus);
        });

        api.onQueueJoined(() => {
            console.log('[useElectron] Queue Joined');
            setInQueue(true);
            info('Fila', 'Você entrou na fila!');
        });

        api.onQueueLeft(() => {
            console.log('[useElectron] Queue Left');
            setInQueue(false);
            info('Fila', 'Você saiu da fila');
        });

        // Match Events
        api.onMatchFound((data) => {
            console.log('[useElectron] Match Found:', data);
            setMatchFound(data as MatchFound);
            success('Partida Encontrada!', 'Aceite para confirmar');
        });

        api.onMatchAccepted((data) => {
            console.log('[useElectron] Match Accepted:', data);
            playerAccepted(data.playerId);
        });

        api.onMatchDeclined((data) => {
            console.log('[useElectron] Match Declined:', data);
            playerDeclined(data.playerId);
        });

        api.onMatchCancelled(() => {
            console.log('[useElectron] Match Cancelled');
            resetMatch();
            warning('Partida Cancelada', 'Alguém recusou ou não aceitou a tempo');
        });

        // Acceptance Timer
        api.onAcceptanceTimer((data) => {
            updateAcceptanceTimer(data.timeRemaining);
        });

        api.onAcceptanceProgress((data) => {
            console.log('[useElectron] Acceptance Progress:', data);
            // O progresso é atualizado pelos eventos de accept/decline individuais
        });

        // Draft Events
        api.onDraftStarted((data) => {
            console.log('[useElectron] Draft Started:', data);
            info('Draft', 'O draft começou!');
        });

        api.onDraftUpdate((data) => {
            console.log('[useElectron] Draft Update:', data);
            setDraftState(data as unknown as DraftState);
        });

        api.onDraftTimer((data) => {
            updateDraftTimer(data.timeRemaining);
        });

        api.onDraftConfirmed((data) => {
            console.log('[useElectron] Draft Confirmed:', data);
            openGameInProgress();
            success('Draft Finalizado', 'A partida vai começar!');
        });

        // Game Events
        api.onGameStarted((data) => {
            console.log('[useElectron] Game Started:', data);
            openGameInProgress();
        });

        // Game ended - abre modal de votação de vencedor
        api.onGameEnded((data) => {
            console.log('[useElectron] Game Ended:', data);
            openWinnerVote();
            info('Partida Finalizada', 'Vote no time vencedor');
        });

        // Winner Vote Events
        api.onWinnerVoteStarted((data) => {
            console.log('[useElectron] Winner Vote Started:', data);
        });

        api.onWinnerVoteProgress((data) => {
            console.log('[useElectron] Winner Vote Progress:', data);
            // Progresso da votação pode ser usado pela UI quando necessário
        });

    }, [
        isElectronEnv,
        setCurrentPlayer,
        setConnected,
        setLCUStatus,
        setSummonerName,
        setQueueStatus,
        setInQueue,
        setMatchFound,
        updateAcceptanceTimer,
        playerAccepted,
        playerDeclined,
        setDraftState,
        updateDraftTimer,
        openGameInProgress,
        openWinnerVote,
        resetMatch,
        success,
        warning,
        info,
    ]);

    const cleanup = useCallback(() => {
        listenersSetup.current = false;
        // Electron não precisa de cleanup explícito para listeners
    }, []);

    // Auto-setup on mount
    useEffect(() => {
        setupListeners();
        return cleanup;
    }, [setupListeners, cleanup]);

    // Game Actions
    const gameActions = {
        acceptMatch: async (matchData: unknown) => {
            if (!isElectronEnv || !globalThis.window.electronAPI?.gameActionAcceptMatch) return false;
            return globalThis.window.electronAPI.gameActionAcceptMatch(matchData);
        },
        declineMatch: async (matchData: unknown) => {
            if (!isElectronEnv || !globalThis.window.electronAPI?.gameActionDeclineMatch) return false;
            return globalThis.window.electronAPI.gameActionDeclineMatch(matchData);
        },
        joinQueue: async (queueData: unknown) => {
            if (!isElectronEnv || !globalThis.window.electronAPI?.gameActionJoinQueue) return false;
            return globalThis.window.electronAPI.gameActionJoinQueue(queueData);
        },
        leaveQueue: async (queueData: unknown) => {
            if (!isElectronEnv || !globalThis.window.electronAPI?.gameActionLeaveQueue) return false;
            return globalThis.window.electronAPI.gameActionLeaveQueue(queueData);
        },
        pickChampion: async (pickData: unknown) => {
            if (!isElectronEnv || !globalThis.window.electronAPI?.gameActionPickChampion) return false;
            return globalThis.window.electronAPI.gameActionPickChampion(pickData);
        },
        banChampion: async (banData: unknown) => {
            if (!isElectronEnv || !globalThis.window.electronAPI?.gameActionBanChampion) return false;
            return globalThis.window.electronAPI.gameActionBanChampion(banData);
        },
        confirmDraft: async (draftData: unknown) => {
            if (!isElectronEnv || !globalThis.window.electronAPI?.gameActionConfirmDraft) return false;
            return globalThis.window.electronAPI.gameActionConfirmDraft(draftData);
        },
        voteWinner: async (voteData: unknown) => {
            if (!isElectronEnv || !globalThis.window.electronAPI?.gameActionVoteWinner) return false;
            return globalThis.window.electronAPI.gameActionVoteWinner(voteData);
        }
    };

    return {
        isElectron: isElectronEnv,
        setupListeners,
        cleanup,
        ...gameActions
    };
}

