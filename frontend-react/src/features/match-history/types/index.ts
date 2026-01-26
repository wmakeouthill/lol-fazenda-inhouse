// Match History Types

import type { Match, Player } from '@/shared/types';

export type MatchTab = 'riot' | 'custom';

export interface MatchHistoryState {
    activeTab: MatchTab;
    expandedMatches: Set<string | number>;
    page: number;
}

export interface MatchStats {
    totalMatches: number;
    wins: number;
    losses: number;
    winRate: number;
    averageKDA: string;
    averageGain: number;
    mostPlayedChampion: string;
    currentStreak: number;
    longestStreak: number;
    totalMMRGained: number;
}
