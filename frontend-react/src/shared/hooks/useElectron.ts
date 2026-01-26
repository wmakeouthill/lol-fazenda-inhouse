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
    acceptMatch: (matchData: any) => Promise<boolean>;
    declineMatch: (matchData: any) => Promise<boolean>;
    joinQueue: (queueData: any) => Promise<boolean>;
    leaveQueue: (queueData: any) => Promise<boolean>;
    pickChampion: (pickData: any) => Promise<boolean>;
    banChampion: (banData: any) => Promise<boolean>;
    confirmDraft: (draftData: any) => Promise<boolean>;
    voteWinner: (voteData: any) => Promise<boolean>;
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
        if (!isElectronEnv || !window.electronAPI || listenersSetup.current) {
            return;
        }

        listenersSetup.current = true;
        console.log('[useElectron] Setting up Electron event listeners');

        const api = window.electronAPI;

        // LCU Status Events
        api.onLCUStatus((event: any, data: any) => {
            console.log('[useElectron] LCU Status:', data);
            setConnected(data.isConnected);
            setLCUStatus({
                isConnected: data.isConnected,
                summoner: data.summoner,
                gameflowPhase: data.gameflowPhase,
            });
        });

        api.onLCUConnected((event: any, summoner: any) => {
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

        api.onLCUDisconnected((event: any) => {
            console.log('[useElectron] LCU Disconnected');
            setConnected(false);
            setCurrentPlayer(null);
            warning('LCU Desconectado', 'League of Legends foi fechado');
        });

        // Queue Events
        api.onQueueUpdate((event: any, data: any) => {
            console.log('[useElectron] Queue Update:', data);
            setQueueStatus(data as QueueStatus);
        });

        api.onQueueJoined((event: any) => {
            console.log('[useElectron] Queue Joined');
            setInQueue(true);
            info('Fila', 'Você entrou na fila!');
        });

        api.onQueueLeft((event: any) => {
            console.log('[useElectron] Queue Left');
            setInQueue(false);
            info('Fila', 'Você saiu da fila');
        });

        // Match Events
        api.onMatchFound((event: any, data: any) => {
            console.log('[useElectron] Match Found:', data);
            setMatchFound(data as MatchFound);
            success('Partida Encontrada!', 'Aceite para confirmar');
        });

        api.onMatchAccepted((event: any, data: any) => {
            console.log('[useElectron] Match Accepted:', data);
            playerAccepted(data.playerId);
        });

        api.onMatchDeclined((event: any, data: any) => {
            console.log('[useElectron] Match Declined:', data);
            playerDeclined(data.playerId);
        });

        api.onMatchCancelled((event: any) => {
            console.log('[useElectron] Match Cancelled');
            resetMatch();
            warning('Partida Cancelada', 'Alguém recusou ou não aceitou a tempo');
        });

        // Acceptance Timer
        api.onAcceptanceTimer((event: any, data: any) => {
            updateAcceptanceTimer(data.timeRemaining);
        });

        api.onAcceptanceProgress((event: any, data: any) => {
            console.log('[useElectron] Acceptance Progress:', data);
            // O progresso é atualizado pelos eventos de accept/decline individuais
        });

        // Draft Events
        api.onDraftStarted((event: any, data: any) => {
            console.log('[useElectron] Draft Started:', data);
            info('Draft', 'O draft começou!');
        });

        api.onDraftUpdate((event: any, data: any) => {
            console.log('[useElectron] Draft Update:', data);
            setDraftState(data as unknown as DraftState);
        });

        api.onDraftTimer((event: any, data: any) => {
            updateDraftTimer(data.timeRemaining);
        });

        api.onDraftConfirmed((event: any, data: any) => {
            console.log('[useElectron] Draft Confirmed:', data);
            openGameInProgress();
            success('Draft Finalizado', 'A partida vai começar!');
        });

        // Game Events
        api.onGameStarted((event: any, data: any) => {
            console.log('[useElectron] Game Started:', data);
            openGameInProgress();
        });

        // Game ended event - usar onWinnerModal (mesmo evento que Angular usa)
        api.onWinnerModal((event: any, data: any) => {
            console.log('[useElectron] Game Ended / Winner Modal:', data);
            openWinnerVote();
            info('Partida Finalizada', 'Vote no time vencedor');
        });

        // Winner Vote Events
        api.onVoteWinner((event: any, data: any) => {
            console.log('[useElectron] Vote Winner:', data);
            // Progresso da votação é atualizado automaticamente
        });

        api.onMatchVoteProgress((event: any, data: any) => {
            console.log('[useElectron] Match Vote Progress:', data);
            // TODO: Atualizar UI com progresso da votação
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
        acceptMatch: async (matchData: any) => {
            if (!isElectronEnv || !window.electronAPI?.gameActionAcceptMatch) return false;
            return window.electronAPI.gameActionAcceptMatch(matchData);
        },
        declineMatch: async (matchData: any) => {
            if (!isElectronEnv || !window.electronAPI?.gameActionDeclineMatch) return false;
            return window.electronAPI.gameActionDeclineMatch(matchData);
        },
        joinQueue: async (queueData: any) => {
            if (!isElectronEnv || !window.electronAPI?.gameActionJoinQueue) return false;
            return window.electronAPI.gameActionJoinQueue(queueData);
        },
        leaveQueue: async (queueData: any) => {
            if (!isElectronEnv || !window.electronAPI?.gameActionLeaveQueue) return false;
            return window.electronAPI.gameActionLeaveQueue(queueData);
        },
        pickChampion: async (pickData: any) => {
            if (!isElectronEnv || !window.electronAPI?.gameActionPickChampion) return false;
            return window.electronAPI.gameActionPickChampion(pickData);
        },
        banChampion: async (banData: any) => {
            if (!isElectronEnv || !window.electronAPI?.gameActionBanChampion) return false;
            return window.electronAPI.gameActionBanChampion(banData);
        },
        confirmDraft: async (draftData: any) => {
            if (!isElectronEnv || !window.electronAPI?.gameActionConfirmDraft) return false;
            return window.electronAPI.gameActionConfirmDraft(draftData);
        },
        voteWinner: async (voteData: any) => {
            if (!isElectronEnv || !window.electronAPI?.gameActionVoteWinner) return false;
            return window.electronAPI.gameActionVoteWinner(voteData);
        }
    };

    return {
        isElectron: isElectronEnv,
        setupListeners,
        cleanup,
        ...gameActions
    };
}

