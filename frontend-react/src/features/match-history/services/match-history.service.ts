// Match History Service

import { api } from '@/shared/services/api';
import type { Match } from '@/shared/types';

export const MatchHistoryService = {
    getLCUMatches: async (start = 0, count = 20): Promise<{ matches: Match[], pagination: any }> => {
        try {
            const response = await api.get('/lcu/matches', { params: { start, count } });
            return {
                matches: response.data.matches || [],
                pagination: response.data.pagination
            };
        } catch (error) {
            console.error('Failed to fetch LCU matches', error);
            throw error;
        }
    },

    getCustomMatches: async (summonerName: string, start = 0, count = 10): Promise<{ matches: Match[], pagination: any }> => {
        try {
            // Using POST typically for search or more complex filters, but GET is standard for lists.
            // The angular implementations used getCustomMatches(identifier).
            const response = await api.get(`/matches/custom/${encodeURIComponent(summonerName)}`, { params: { start, count } });
            return {
                matches: response.data.matches || [],
                pagination: response.data.pagination
            };
        } catch (error) {
            console.error('Failed to fetch Custom matches', error);
            throw error;
        }
    }
};
