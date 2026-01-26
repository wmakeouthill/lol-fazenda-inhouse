// Dashboard Hooks
// Migrated from Angular dashboard.ts component logic

import { useEffect, useCallback, useMemo, useRef } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/shared/services/api';
import type { Player, Match } from '@/shared/types';
import type { DashboardStats, RankInfo, UseDashboardReturn } from '../types/dashboard.types';

// Tips array moved to useDashboardStats
import { useDashboardStats } from './useDashboardStats';

function getPlayerIdentifier(player: Player | null): string {
    if (!player) return '';
    if (player.displayName?.trim()) return player.displayName;
    if (player.summonerName) return player.summonerName;
    if (player.gameName && player.tagLine) return `${player.gameName}#${player.tagLine}`;
    return player.id?.toString() || 'unknown';
}

export function useDashboard(player: Player | null): UseDashboardReturn {
    const queryClient = useQueryClient();
    const lastPlayerIdentifier = useRef('');

    // Track if we need to reload data when player changes
    const currentIdentifier = getPlayerIdentifier(player);
    const shouldReload = currentIdentifier !== lastPlayerIdentifier.current;

    useEffect(() => {
        if (shouldReload && currentIdentifier) {
            lastPlayerIdentifier.current = currentIdentifier;
        }
    }, [currentIdentifier, shouldReload]);

    // Fetch recent matches
    const {
        data: recentMatchesData,
        isLoading: isLoadingMatches,
        error: matchesError,
        refetch: refetchMatches
    } = useQuery({
        queryKey: ['dashboard-matches', currentIdentifier],
        queryFn: async () => {
            if (!player?.id) return [];

            try {
                // Try to get custom matches from backend
                const response = await api.get(`/matches/player/${player.id}/recent`, {
                    params: { limit: 5 }
                });
                return response.data.matches || [];
            } catch {
                // Fallback to mock data
                return generateMockMatches();
            }
        },
        enabled: !!player?.id,
        staleTime: 5 * 60 * 1000, // 5 minutes
        retry: 1,
    });

    // Fetch custom matches count
    const {
        data: customMatchesCount = 0,
        isLoading: isLoadingCustomCount,
    } = useQuery({
        queryKey: ['custom-matches-count', currentIdentifier],
        queryFn: async () => {
            if (!player?.id) return 0;

            try {
                const response = await api.get(`/matches/player/${player.id}/count`);
                return response.data.count || 0;
            } catch {
                return 0;
            }
        },
        enabled: !!player?.id,
        staleTime: 5 * 60 * 1000,
    });

    // Fetch leaderboard position
    const {
        data: leaderboardPosition = 0,
    } = useQuery({
        queryKey: ['leaderboard-position', currentIdentifier],
        queryFn: async () => {
            if (!player) return 0;

            try {
                const response = await api.get('/leaderboard', { params: { limit: 200 } });
                if (response.data.success) {
                    const rank = response.data.data.findIndex(
                        (p: Player) => getPlayerIdentifier(p) === getPlayerIdentifier(player)
                    ) + 1;
                    return rank > 0 ? rank : 0;
                }
                return 0;
            } catch {
                return 0;
            }
        },
        enabled: !!player,
        staleTime: 5 * 60 * 1000,
    });

    // Recent matches with type safety
    const recentMatches: Match[] = recentMatchesData || [];

    // Use stats calculation hook
    const {
        winRate, totalGames, highestMMR,
        currentStreak, streakType, todayWins, currentTip, getRankColor
    } = useDashboardStats(player, recentMatches);

    // Override leaderboard position with fetched one
    const stats: DashboardStats = useMemo(() => ({
        winRate,
        totalGames,
        leaderboardPosition,
        highestMMR,
        currentStreak,
        streakType,
        todayWins,
        customMatchesCount,
    }), [winRate, totalGames, leaderboardPosition, highestMMR, currentStreak, streakType, todayWins, customMatchesCount]);

    // Rank info
    const rankInfo: RankInfo = useMemo(() => {
        const soloQueue = player?.rankedData?.soloQueue;
        const flexQueue = player?.rankedData?.flexQueue;
        const basicRank = player?.rank;

        const hasSoloRank = !!(soloQueue?.tier || basicRank?.tier);
        const hasFlexRank = !!flexQueue?.tier;

        let status = 'Unranked';
        if (!hasSoloRank && !hasFlexRank) {
            status = 'Unranked';
        }

        return {
            soloQueue: {
                display: soloQueue
                    ? `${soloQueue.tier} ${soloQueue.rank || 'IV'}`
                    : basicRank
                        ? (basicRank.display || `${basicRank.tier} ${basicRank.rank}`)
                        : 'Unranked',
                lp: soloQueue?.lp ?? basicRank?.lp ?? 0,
                hasRank: hasSoloRank,
            },
            flexQueue: {
                display: flexQueue
                    ? `${flexQueue.tier} ${flexQueue.rank || 'IV'}`
                    : 'Unranked',
                lp: flexQueue?.lp ?? 0,
                hasRank: hasFlexRank,
            },
            color: getRankColor(soloQueue?.tier || basicRank?.tier),
            status,
        };
    }, [player, getRankColor]);

    // Actions
    const refreshData = useCallback(() => {
        queryClient.invalidateQueries({ queryKey: ['dashboard-matches'] });
        queryClient.invalidateQueries({ queryKey: ['custom-matches-count'] });
        queryClient.invalidateQueries({ queryKey: ['leaderboard-position'] });
    }, [queryClient]);

    const loadRecentMatches = useCallback(() => {
        refetchMatches();
    }, [refetchMatches]);

    return {
        stats,
        rankInfo,
        recentMatches,
        currentTip,
        isLoadingMatches,
        isLoadingCustomCount,
        matchHistoryError: matchesError ? 'Erro ao carregar histórico' : null,
        refreshData,
        loadRecentMatches,
    };
}

// Mock data generator
function generateMockMatches(): Match[] {
    return [
        {
            id: 1,
            timestamp: Date.now() - 1000 * 60 * 30,
            isVictory: true,
            duration: 1800,
            mmrChange: 15,
            gameMode: 'Personalizada',
            champion: 'Jinx',
            kda: '12/3/8'
        },
        {
            id: 2,
            timestamp: Date.now() - 1000 * 60 * 60 * 2,
            isVictory: false,
            duration: 1500,
            mmrChange: -12,
            gameMode: 'ARAM',
            champion: 'Yasuo',
            kda: '8/7/5'
        },
        {
            id: 3,
            timestamp: Date.now() - 1000 * 60 * 60 * 5,
            isVictory: true,
            duration: 2100,
            mmrChange: 18,
            gameMode: 'Personalizada',
            champion: 'Thresh',
            kda: '2/2/18'
        }
    ];
}
