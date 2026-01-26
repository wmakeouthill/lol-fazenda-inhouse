// Queue Hook
// Migrated from queue.ts logic

import { useState, useCallback, useEffect, useMemo } from 'react';
import { useQueueStore } from '@/stores/queue.store';
import { useAuthStore } from '@/stores/auth.store';
import { useDiscord } from '@/shared/hooks/useDiscord';
import { useLaneSelector } from './useLaneSelector';
import type { QueuePreferences } from '@/shared/types';
import type { QueuePlayerDisplay } from '../types/queue.types';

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
        joinDiscordQueue // Hook-based join (if needed, but store handles it mostly)
    } = useDiscord();

    // Local state
    const [activeTab, setActiveTab] = useState<'queue' | 'lobby' | 'all'>('all');
    const [showLaneSelector, setShowLaneSelector] = useState(false);
    const [queueTimer, setQueueTimer] = useState(0);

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
                interval = window.setInterval(updateTimer, 1000);
            } else {
                // Fallback local timer if not found yet (should happen rarely)
                interval = window.setInterval(() => {
                    setQueueTimer(t => t + 1);
                }, 1000);
            }
        } else {
            setQueueTimer(0);
        }

        return () => clearInterval(interval);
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

    // Combined players list for table
    const displayPlayers = useMemo(() => {
        if (activeTab === 'queue') {
            // Only queue players
            return queueStatus.playersInQueueList;
        } else if (activeTab === 'lobby') {
            // Only lobby users (mocking queue-like structure for table)
            // This is tricky because table expects QueuePlayerDisplay.
            // The original angular component had two separate tables for 'queue' and 'lobby/all'.
            // We might want to expose both lists separately and let the component decide.
        }
        return queueStatus.playersInQueueList;
    }, [activeTab, queueStatus.playersInQueueList, discordUsers]);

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

        // Helpers
        checkPlayerOnDiscord
    };
}
