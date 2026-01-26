// Lane Selector Hook
// Migrated from lane-selector.ts logic

import { useState, useCallback, useEffect } from 'react';
import { useDiscord } from '@/shared/hooks/useDiscord';
import type { QueuePreferences } from '@/shared/types';
import type { Lane } from '../types/queue.types';

export const LANES: Lane[] = [
    { id: 'top', name: 'Topo', icon: '🛡️', description: 'Tanques e Lutadores' },
    { id: 'jungle', name: 'Selva', icon: '🌲', description: 'Controle de Objetivos' },
    { id: 'mid', name: 'Meio', icon: '⚡', description: 'Magos e Assassinos' },
    { id: 'bot', name: 'Atirador', icon: '🏹', description: 'Dano Sustentado' }, // 'bot' alias for 'adc' legacy
    { id: 'support', name: 'Suporte', icon: '🛡️', description: 'Proteção e Utilidade' }
];

export function useLaneSelector(
    isVisible: boolean,
    currentPreferences: QueuePreferences,
    currentSummonerName: string
) {
    const [selectedPrimary, setSelectedPrimary] = useState(currentPreferences.primaryLane);
    const [selectedSecondary, setSelectedSecondary] = useState(currentPreferences.secondaryLane);
    const { checkPlayerOnDiscord } = useDiscord();
    const [isPlayerOnDiscord, setIsPlayerOnDiscord] = useState(false);

    // Reset state when modal opens
    useEffect(() => {
        if (isVisible) {
            setSelectedPrimary(currentPreferences.primaryLane);
            setSelectedSecondary(currentPreferences.secondaryLane);
            setIsPlayerOnDiscord(checkPlayerOnDiscord(currentSummonerName));
        }
    }, [isVisible, currentPreferences, currentSummonerName, checkPlayerOnDiscord]);

    // Handlers
    const selectPrimaryLane = useCallback((laneId: string) => {
        setSelectedPrimary(laneId);
        if (selectedSecondary === laneId) {
            setSelectedSecondary('');
        }
    }, [selectedSecondary]);

    const selectSecondaryLane = useCallback((laneId: string) => {
        if (laneId !== selectedPrimary) {
            setSelectedSecondary(laneId);
        }
    }, [selectedPrimary]);

    const isValidSelection = useCallback(() => {
        return selectedPrimary !== '' &&
            selectedSecondary !== '' &&
            isPlayerOnDiscord;
    }, [selectedPrimary, selectedSecondary, isPlayerOnDiscord]);

    return {
        lanes: LANES,
        selectedPrimary,
        selectedSecondary,
        isPlayerOnDiscord,
        selectPrimaryLane,
        selectSecondaryLane,
        isValidSelection,
        getLaneName: (id: string) => LANES.find(l => l.id === id)?.name || id,
        getLaneIcon: (id: string) => LANES.find(l => l.id === id)?.icon || '❓'
    };
}
