// Queue Hook
// Migrated from queue.ts logic

import { useState, useCallback, useEffect, useMemo } from 'react';
import { useQueueStore } from '@/stores/queue.store';
import { useAuthStore } from '@/stores/auth.store';
import { useDiscord } from '@/shared/hooks/useDiscord';
import { api } from '@/shared/services/api';
import type { QueuePreferences } from '@/shared/types';

export function useQueue() {
    const queueStatus = useQueueStore(s => s.queueStatus) || {
        isActive: false,
        playersInQueue: 0,
        playersInQueueList: [],
        estimatedMatchTime: 0,
        averageWaitTime: 0,
        averageMMR: 0,
        isCurrentPlayerInQueue: false
    };
    const { isInQueue, joinQueue, leaveQueue } = useQueueStore();
    const { currentPlayer } = useAuthStore();
    const {
        isConnected: isDiscordConnected,
        users: discordUsers,
        checkPlayerOnDiscord,
        isDataStale,
        refreshDiscordData,
    } = useDiscord();

    // Local state
    const [activeTab, setActiveTab] = useState<'queue' | 'lobby' | 'all'>('all');
    const [showLaneSelector, setShowLaneSelector] = useState(false);
    const [queueTimer, setQueueTimer] = useState(0);
    const [isRefreshing, setIsRefreshing] = useState(false);

    // Timer logic
    useEffect(() => {
        let interval: number;

        if (isInQueue && currentPlayer?.displayName) {
            // Find current player in queue list to get real join time
            const playerInQueue = queueStatus.playersInQueueList?.find(
                p => p.summonerName === currentPlayer.displayName || p.isCurrentPlayer
            );

            if (playerInQueue?.joinTime) {
                // Sync with server time
                const updateTimer = () => {
                    const joinTime = new Date(playerInQueue.joinTime).getTime();
                    const now = Date.now();
                    const diffSeconds = Math.max(0, Math.floor((now - joinTime) / 1000));
                    setQueueTimer(diffSeconds);
                };

                updateTimer(); // Initial update
                interval = globalThis.window.setInterval(updateTimer, 1000);
            } else {
                // Fallback local timer if not found yet (should happen rarely)
                interval = globalThis.window.setInterval(() => {
                    setQueueTimer(t => t + 1);
                }, 1000);
            }
        } else {
            setQueueTimer(0);
        }

        return () => {
            if (interval) clearInterval(interval);
        };
    }, [isInQueue, currentPlayer, queueStatus.playersInQueueList]);

    // Computed
    const canJoinQueue = useMemo(() => {
        if (isInQueue) return false;
        if (!currentPlayer?.displayName) return false;
        if (!isDiscordConnected) return false;
        if (!queueStatus.isActive) return false;

        // Check if player is on discord (with loose matching)
        const isOnDiscord = checkPlayerOnDiscord(currentPlayer.displayName);
        if (!isOnDiscord) return false;

        return true;
    }, [isInQueue, currentPlayer, isDiscordConnected, queueStatus.isActive, checkPlayerOnDiscord]);

    const queueHealthColor = useMemo(() => {
        if (!queueStatus.isActive) return '#ff4444';
        if (queueStatus.playersInQueue >= 10) return '#44ff44';
        if (queueStatus.playersInQueue >= 5) return '#ffaa44';
        return '#ff8844';
    }, [queueStatus]);

    const estimatedTimeText = useMemo(() => {
        const totalSeconds = queueStatus.estimatedMatchTime;
        if (!totalSeconds) return 'Calculando...';

        const minutes = Math.floor(totalSeconds / 60);
        const seconds = totalSeconds % 60;
        return minutes > 0 ? `~${minutes}m ${seconds}s` : `~${seconds}s`;
    }, [queueStatus.estimatedMatchTime]);

    const timerDisplay = useMemo(() => {
        const minutes = Math.floor(queueTimer / 60);
        const seconds = queueTimer % 60;
        return `${minutes.toString().padStart(2, '0')}:${seconds.toString().padStart(2, '0')}`;
    }, [queueTimer]);

    // Helper functions (matching Angular component)
    const calculateTimeInQueue = useCallback((joinTime: string | Date): string => {
        try {
            const joinTimeDate = typeof joinTime === 'string' ? new Date(joinTime) : joinTime;
            const now = new Date();
            const diffMs = now.getTime() - joinTimeDate.getTime();

            if (diffMs < 0) return '0s';

            const diffSeconds = Math.floor(diffMs / 1000);
            const minutes = Math.floor(diffSeconds / 60);
            const seconds = diffSeconds % 60;

            return minutes > 0 ? `${minutes}m ${seconds}s` : `${seconds}s`;
        } catch (error) {
            console.warn('⚠️ [Queue] Erro ao calcular tempo na fila:', error);
            return '0s';
        }
    }, []);

    const getTimeInQueue = useCallback((player: any): string => {
        if (!player?.joinTime) return '0s';
        return calculateTimeInQueue(player.joinTime);
    }, [calculateTimeInQueue]);

    const hasLinkedNickname = useCallback((user: any): boolean => {
        if (user?.linkedNickname) {
            if (typeof user.linkedNickname === 'string') return true;
            if (typeof user.linkedNickname === 'object' &&
                user.linkedNickname.gameName &&
                user.linkedNickname.tagLine) return true;
        }
        if (user?.linkedDisplayName && typeof user.linkedDisplayName === 'string') return true;
        return false;
    }, []);

    const getLinkedNickname = useCallback((user: any): string => {
        if (!user?.linkedNickname) return '';

        if (typeof user.linkedNickname === 'string') {
            return user.linkedNickname;
        }

        if (typeof user.linkedNickname === 'object' &&
            user.linkedNickname.gameName &&
            user.linkedNickname.tagLine) {
            const tagLine = user.linkedNickname.tagLine.startsWith('#')
                ? user.linkedNickname.tagLine
                : `#${user.linkedNickname.tagLine}`;
            return `${user.linkedNickname.gameName}${tagLine}`;
        }

        if (user.linkedDisplayName && typeof user.linkedDisplayName === 'string') {
            return user.linkedDisplayName;
        }

        return '[Vinculado]';
    }, []);

    const isUserInQueue = useCallback((user: any): boolean => {
        if (!queueStatus?.playersInQueueList || !hasLinkedNickname(user)) {
            return false;
        }

        const linkedNickname = getLinkedNickname(user);
        if (!linkedNickname) return false;

        // Check if current player
        if (currentPlayer?.displayName) {
            const normalizedLinked = linkedNickname.toLowerCase().trim();
            const normalizedCurrent = currentPlayer.displayName.toLowerCase().trim();
            if (normalizedLinked === normalizedCurrent) {
                const currentPlayerInQueue = queueStatus.playersInQueueList.find((p: any) =>
                    p.isCurrentPlayer === true
                );
                if (currentPlayerInQueue) return true;
            }
        }

        // Check in queue list
        const playerInQueue = queueStatus.playersInQueueList.find((player: any) => {
            const playerFullName = player.tagLine ? `${player.summonerName}#${player.tagLine}` : player.summonerName;
            return playerFullName === linkedNickname ||
                player.summonerName === linkedNickname ||
                playerFullName.toLowerCase() === linkedNickname.toLowerCase() ||
                player.summonerName.toLowerCase() === linkedNickname.toLowerCase();
        });

        return !!playerInQueue;
    }, [queueStatus, currentPlayer, hasLinkedNickname, getLinkedNickname]);

    const isCurrentPlayer = useCallback((player: any): boolean => {
        if (player?.isCurrentPlayer === true) return true;

        if (!currentPlayer?.displayName) return false;

        const currentDisplayName = currentPlayer.displayName;
        const playerFullName = player.tagLine ? `${player.summonerName}#${player.tagLine}` : player.summonerName;

        return playerFullName === currentDisplayName ||
            player.summonerName === currentDisplayName ||
            playerFullName.toLowerCase() === currentDisplayName.toLowerCase() ||
            player.summonerName.toLowerCase() === currentDisplayName.toLowerCase();
    }, [currentPlayer]);

    const refreshPlayersData = useCallback(async () => {
        if (isRefreshing) return;

        setIsRefreshing(true);
        try {
            // Trigger refresh in store
            await useQueueStore.getState().refresh?.();
            // Also reload page data if needed
            globalThis.window.location.reload();
        } catch (error) {
            console.error('Failed to refresh queue data', error);
        } finally {
            setTimeout(() => setIsRefreshing(false), 3000);
        }
    }, [isRefreshing]);

    const inviteToLink = useCallback(async (user: any) => {
        // Precisamos do summoner logado no LoL para criar o vínculo
        if (!currentPlayer?.displayName) {
            alert('Abra o League of Legends e faça login para vincular sua conta.');
            return;
        }

        // O discord_id já está disponível no objeto `user` que vem do canal de voz (via bot).
        // Usamos ele diretamente — sem precisar de Discord IPC nem Electron.
        const discordId = user?.id;
        const discordUsername = user?.displayName || user?.username || discordId;

        if (!discordId) {
            alert('Não foi possível identificar o usuário Discord. Tente novamente.');
            return;
        }

        try {
            const response = await api.post('/discord/auto-link', null, {
                params: {
                    discord_id: discordId,
                    discord_username: discordUsername,
                    summoner_name: currentPlayer.displayName,
                },
            });

            const action = response.data?.action;
            if (action === 'unchanged') {
                // Já estava vinculado — garante que a lista reflita o estado atual
            }
            // Recarrega os dados do Discord para refletir o novo vínculo
            try {
                await refreshDiscordData();
            } catch (_) { /* não crítico */ }
        } catch (error: any) {
            console.error('[vincular] Falhou ao vincular via API:', error);
            const detail = error?.response?.data?.detail || error?.message || 'Erro desconhecido';
            alert(`Erro ao vincular: ${detail}`);
        }
    }, [currentPlayer, refreshDiscordData]);

    // Handlers
    const handleJoinClick = useCallback(() => {
        setShowLaneSelector(true);
    }, []);

    const handleConfirmJoin = useCallback((prefs: QueuePreferences) => {
        setShowLaneSelector(false);

        if (currentPlayer?.displayName) {
            joinQueue(prefs);
        }
    }, [joinQueue, currentPlayer]);

    const handleLeaveClick = useCallback(() => {
        leaveQueue();
    }, [leaveQueue]);

    return {
        // State
        queueStatus,
        isInQueue,
        currentPlayer,
        isDiscordConnected,
        discordUsers,
        activeTab,
        showLaneSelector,
        queueTimer,
        isRefreshing,
        isDataStale,

        // Computed
        canJoinQueue,
        queueHealthColor,
        estimatedTimeText,
        timerDisplay,

        // Actions
        setActiveTab,
        setShowLaneSelector,
        handleJoinClick,
        handleConfirmJoin,
        handleLeaveClick,
        refreshPlayersData,

        // Helpers
        checkPlayerOnDiscord,
        getTimeInQueue,
        hasLinkedNickname,
        getLinkedNickname,
        isUserInQueue,
        isCurrentPlayer,
        inviteToLink,
    };
}
