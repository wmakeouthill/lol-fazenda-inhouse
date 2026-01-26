// useMatchFound Hook

import { useEffect, useMemo, useState } from 'react';
import { useMatchStore } from '@/stores/match.store';
import { useAuthStore } from '@/stores/auth.store';
import { useAudio } from '@/shared/hooks/useAudio';
import { useElectron } from '@/shared/hooks/useElectron';
import type { MatchFound, UnifiedTeamPlayer } from '@/shared/types'; // Assuming types exist

export function useMatchFound() {
    const { currentMatch: matchData } = useMatchStore();
    const { acceptMatch, declineMatch } = useElectron();
    const { currentPlayer } = useAuthStore();
    const { playMatchFound, stopMatchFound } = useAudio();

    const [timeLeft, setTimeLeft] = useState(30);

    const isVisible = useMemo(() => {
        return matchData?.phase === 'match_found';
    }, [matchData]);

    // Audio effect
    useEffect(() => {
        if (isVisible && matchData) {
            playMatchFound();
        } else {
            stopMatchFound();
        }
        return () => stopMatchFound(); // Cleanup
    }, [isVisible, matchData?.matchId, playMatchFound, stopMatchFound]);

    // Timer effect
    useEffect(() => {
        if (!isVisible || !matchData) return;

        // Set initial time from matchData if available, else 30
        setTimeLeft(matchData.acceptanceTimer || 30); // Note: Store might update this or we decrement local

        // Store usually handles countdown via socket updates, but local fallback is good
        // If store updates `matchData.acceptanceTimer`, we should sync with it.
        // If WebSocket sends updates, matchData will change.

        // For smoothness, we can just rely on matchData updates if they are frequent (1s).
        // Let's assume matchStore updates matchData every second via WS.
    }, [matchData?.acceptanceTimer, isVisible]);

    // If matchData doesn't update frequently, we might need a local interval synced to it.
    // Assuming matchData updates for now.

    const handleAccept = () => {
        if (matchData) acceptMatch(matchData.matchId);
        stopMatchFound();
    };

    const handleDecline = () => {
        if (matchData) declineMatch(matchData.matchId);
        stopMatchFound();
    };

    // Helper getters
    const getTeamPlayers = (side: 'blue' | 'red'): UnifiedTeamPlayer[] => {
        if (!matchData?.teams) return [];
        return matchData.teams[side].players || [];
    };

    // Sort players (Top > Jungle > Mid > Bot > Supp)
    const sortPlayers = (players: UnifiedTeamPlayer[]) => {
        const laneOrder = ['top', 'jungle', 'mid', 'bot', 'adc', 'support', 'fill'];

        return [...players].sort((a, b) => {
            // If teamIndex exists, use it
            if (a.teamIndex !== undefined && b.teamIndex !== undefined) {
                return a.teamIndex - b.teamIndex;
            }

            const laneA = (a.assignedLane || a.primaryLane || 'fill').toLowerCase();
            const laneB = (b.assignedLane || b.primaryLane || 'fill').toLowerCase();

            let idxA = laneOrder.indexOf(laneA);
            let idxB = laneOrder.indexOf(laneB);

            if (idxA === -1) idxA = 99;
            if (idxB === -1) idxB = 99;

            return idxA - idxB;
        });
    };

    // Stats
    const acceptedCount = useMemo(() => {
        if (!matchData) return 0;
        const all = [...(matchData.teams?.blue?.players || []), ...(matchData.teams?.red?.players || [])];
        return all.filter(p => p.acceptanceStatus === 'accepted').length;
    }, [matchData]);

    const totalCount = 10;
    const progressPercent = (acceptedCount / totalCount) * 100;

    return {
        matchData,
        isVisible,
        timeLeft: matchData?.acceptanceTimer || timeLeft,
        handleAccept,
        handleDecline,
        getTeamPlayers,
        sortPlayers,
        acceptedCount,
        totalCount,
        progressPercent,
        currentPlayer
    };
}
