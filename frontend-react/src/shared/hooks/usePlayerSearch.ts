import { useState } from 'react';
import { api } from '@/shared/services/api';
import type { Player } from '@/shared/types';

export function usePlayerSearch() {
    const [isLoading, setIsLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const mapApiResponseToPlayer = (data: any): Player => {
        const lcuData = data.lcu || data.lcuData || {};
        const riotData = data.riotApi || data.riotData || data.riotAccount || data;

        const gameName = riotData.gameName || lcuData.displayName || riotData.name || 'Unknown';
        const tagLine = riotData.tagLine || null;

        // Helper to calc MMR
        const calculateMMR = (d: any): number => {
            const sq = d.soloQueue || d.rankedData?.soloQueue;
            if (!sq?.tier) return 1200;
            const tierMap: Record<string, number> = {
                'IRON': 800, 'BRONZE': 1000, 'SILVER': 1200, 'GOLD': 1400,
                'PLATINUM': 1700, 'EMERALD': 2000, 'DIAMOND': 2300,
                'MASTER': 2600, 'GRANDMASTER': 2900, 'CHALLENGER': 3200
            };
            const base = tierMap[sq.tier] || 1200;
            return Math.round(base + (sq.leaguePoints || 0) * 0.8);
        };

        return {
            id: riotData.id || lcuData.summonerId || 0,
            summonerName: gameName,
            tagLine,
            summonerId: String(riotData.id || lcuData.summonerId || '0'),
            puuid: riotData.puuid || lcuData.puuid || '',
            profileIconId: riotData.profileIconId || lcuData.profileIconId || 1,
            summonerLevel: riotData.summonerLevel || lcuData.summonerLevel || 30,
            region: riotData.region || 'br1',
            currentMMR: calculateMMR(riotData),
            // ... other fields
            rank: riotData.soloQueue ? {
                tier: riotData.soloQueue.tier,
                rank: riotData.soloQueue.rank,
                lp: riotData.soloQueue.leaguePoints,
                display: `${riotData.soloQueue.tier} ${riotData.soloQueue.rank}`
            } : undefined
        };
    };

    const searchByRiotId = async (riotId: string, region = 'br1'): Promise<Player> => {
        setIsLoading(true);
        setError(null);
        try {
            const response = await api.get(`/player/details/${encodeURIComponent(riotId)}?region=${region}`);
            return mapApiResponseToPlayer(response.data);
        } catch (e: any) {
            const msg = e.response?.data?.message || 'Erro ao buscar jogador';
            setError(msg);
            throw new Error(msg);
        } finally {
            setIsLoading(false);
        }
    };

    const smartSearch = async (identifier: string, region = 'br1') => {
        const clean = identifier.trim();
        if (clean.includes('#')) return searchByRiotId(clean, region);
        // Add PUUID/SummonerName logic if needed
        return searchByRiotId(clean, region); // Fallback
    };

    const suggestFormat = (input: string): string => {
        if (!input) return 'Digite: Nome#TAG';
        if (input.includes('#')) {
            const parts = input.split('#');
            if (parts.length !== 2) return 'Formato: Nome#TAG';
            return 'Formato correto!';
        }
        return `Para "${input}", use: ${input}#TAG`;
    };

    return {
        searchByRiotId,
        smartSearch,
        suggestFormat,
        isLoading,
        error
    };
}
