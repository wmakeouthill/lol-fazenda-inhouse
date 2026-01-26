// useMatchHistory Hook

import { useState, useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { MatchHistoryService } from '../services/match-history.service';
import { useAuthStore } from '@/stores/auth.store';
import type { MatchTab, MatchStats } from '../types';
// import type { Match } from '@/shared/types';

export function useMatchHistory() {
    const { currentPlayer } = useAuthStore();
    const [activeTab, setActiveTab] = useState<MatchTab>('riot');
    const [page, setPage] = useState(0);
    const [expandedMatches, setExpandedMatches] = useState<Set<number | string>>(new Set());

    // Data Fetching
    const {
        data: lcuData,
        isLoading: isLoadingLCU,
        error: errorLCU,
        // refetch: refetchLCU
    } = useQuery({
        queryKey: ['matches', 'riot', page],
        queryFn: () => MatchHistoryService.getLCUMatches(page * 20, 20),
        enabled: activeTab === 'riot' && !!currentPlayer
    });

    const {
        data: customData,
        isLoading: isLoadingCustom,
        error: errorCustom,
        // refetch: refetchCustom
    } = useQuery({
        queryKey: ['matches', 'custom', currentPlayer?.displayName, page],
        queryFn: () => MatchHistoryService.getCustomMatches(
            currentPlayer?.displayName ? `${currentPlayer.displayName}#${currentPlayer.tagLine}` : '',
            page * 10,
            10
        ),
        enabled: activeTab === 'custom' && !!currentPlayer?.displayName
    });

    // Derived State
    const currentMatches = useMemo(() => {
        if (activeTab === 'riot') return lcuData?.matches || [];
        return customData?.matches || [];
    }, [activeTab, lcuData, customData]);

    const isLoading = activeTab === 'riot' ? isLoadingLCU : isLoadingCustom;
    const error = activeTab === 'riot' ? errorLCU : errorCustom;

    // Stats Calculations
    const stats = useMemo<MatchStats>(() => {
        const matches = currentMatches;
        if (!matches.length) return {
            totalMatches: 0, wins: 0, losses: 0, winRate: 0,
            averageKDA: '0.0', averageGain: 0, mostPlayedChampion: '-',
            currentStreak: 0, longestStreak: 0, totalMMRGained: 0
        };

        let wins = 0;
        let totalKills = 0, totalDeaths = 0, totalAssists = 0;
        let totalGain = 0;
        const championCounts: Record<string, number> = {};

        // Streaks
        let currentStreak = 0;
        let longestStreak = 0;
        let tempStreak = 0;

        matches.forEach(match => {
            const isWin = match.playerStats?.isWin;
            if (isWin) {
                wins++;
                totalGain += (match.playerStats?.lpChange || 0); // Only positive? or net generic
                tempStreak++;
            } else {
                totalGain += (match.playerStats?.lpChange || 0);
                longestStreak = Math.max(longestStreak, tempStreak);
                tempStreak = 0;
            }

            // KDA
            totalKills += match.playerStats?.kills || 0;
            totalDeaths += match.playerStats?.deaths || 0;
            totalAssists += match.playerStats?.assists || 0;

            // Champ
            const champ = match.playerStats?.champion || 'Unknown';
            championCounts[champ] = (championCounts[champ] || 0) + 1;
        });

        // Finalize streak
        longestStreak = Math.max(longestStreak, tempStreak);
        // Current streak logic depends on match order (assuming desc date)
        // Simple mock for now as logic is complex on array order

        // Most played
        const mostPlayed = Object.entries(championCounts).sort((a, b) => b[1] - a[1])[0]?.[0] || 'None';

        return {
            totalMatches: matches.length,
            wins,
            losses: matches.length - wins,
            winRate: (wins / matches.length) * 100,
            averageKDA: `${(totalKills / matches.length).toFixed(1)}/${(totalDeaths / matches.length).toFixed(1)}/${(totalAssists / matches.length).toFixed(1)}`,
            averageGain: totalGain / matches.length,
            mostPlayedChampion: mostPlayed,
            currentStreak, // TODO: Implement real streak based on sorted dates
            longestStreak,
            totalMMRGained: totalGain
        };
    }, [currentMatches]);

    // Actions
    const toggleMatch = (id: number | string) => {
        const newSet = new Set(expandedMatches);
        if (newSet.has(id)) newSet.delete(id);
        else newSet.add(id);
        setExpandedMatches(newSet);
    };

    const loadMore = () => {
        setPage(p => p + 1);
        // This assumes fetch pulls 'next' page, but useQuery key change will replace data.
        // For infinite scroll, useInfiniteQuery is better.
        // For standard pagination, this replaces.
        // I'll stick to pagination replacement for now to match simplicity.
    };

    return {
        activeTab,
        setActiveTab,
        currentMatches,
        stats,
        isLoading,
        error,
        toggleMatch,
        isExpanded: (id: number | string) => expandedMatches.has(id),
        loadMore,
        hasMore: false, // TODO: implement based on pagination total
        currentPlayer
    };
}
