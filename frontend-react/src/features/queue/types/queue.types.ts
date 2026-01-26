// Queue Feature Types
// Shared types for Queue and LaneSelector

import type { Player, QueueStatus, QueuePreferences } from '@/shared/types';

export interface Lane {
    id: string;
    name: string;
    icon: string;
    description: string;
}

export interface LaneSelectorProps {
    isVisible: boolean;
    currentPreferences: QueuePreferences;
    currentSummonerName: string;
    onClose: () => void;
    onConfirm: (prefs: QueuePreferences) => void;
}

// Player in queue display type (extends backend type with frontend specific fields if needed)
export interface QueuePlayerDisplay {
    summonerName: string;
    tagLine?: string;
    primaryLane: string;
    secondaryLane: string;
    mmr: number;
    joinTime: string | Date;
    isCurrentPlayer: boolean;
    queuePosition: number;
}
