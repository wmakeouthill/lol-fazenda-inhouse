// Dashboard Feature Types
// Migrated from Angular dashboard.ts

import type { Player, QueueStatus, Match } from '@/shared/types';

export interface DashboardProps {
    player: Player | null;
    queueStatus: QueueStatus;
    onJoinQueue: () => void;
    onViewHistory: () => void;
    onOpenSettings: () => void;
}

export interface DashboardStats {
    winRate: number;
    totalGames: number;
    leaderboardPosition: number;
    highestMMR: number;
    currentStreak: number;
    streakType: string;
    todayWins: number;
    customMatchesCount: number;
}

export interface RankInfo {
    soloQueue: {
        display: string;
        lp: number;
        hasRank: boolean;
    };
    flexQueue: {
        display: string;
        lp: number;
        hasRank: boolean;
    };
    color: string;
    status: string;
}

export interface Tip {
    title: string;
    description: string;
}

export interface UseDashboardReturn {
    // Data
    stats: DashboardStats;
    rankInfo: RankInfo;
    recentMatches: Match[];
    currentTip: Tip;

    // Loading states
    isLoadingMatches: boolean;
    isLoadingCustomCount: boolean;
    matchHistoryError: string | null;

    // Actions
    refreshData: () => void;
    loadRecentMatches: () => void;
}
