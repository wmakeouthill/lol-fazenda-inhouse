import { useMemo } from 'react';
import type { Player, Match } from '@/shared/types';

export function useDashboardStats(player: Player | null, recentMatches: Match[] = []) {

    // Tips array matching Angular logic
    const tips = useMemo(() => [
        {
            title: "Mantenha a calma",
            description: "Jogadores com mentalidade positiva ganham 23% mais partidas. Foque no próximo play, não no último erro!"
        },
        {
            title: "Ward é vida",
            description: "Colocar wards nos momentos certos pode decidir uma partida. Visão é controle de mapa!"
        },
        {
            title: "CS é fundamental",
            description: "10 CS equivalem a 1 kill em gold. Foque em farm consistente para dominar o mid game."
        },
        {
            title: "Jogue com seu time",
            description: "League é um jogo de equipe. Coordenação vale mais que individual skill na maioria das situações."
        }
    ], []);

    const currentTip = useMemo(() => {
        const index = new Date().getDate() % tips.length;
        return tips[index];
    }, [tips]);

    const winRate = useMemo(() => {
        if (player?.rankedData?.soloQueue) {
            const solo = player.rankedData.soloQueue;
            const total = (solo.wins || 0) + (solo.losses || 0);
            if (total > 0) return Math.round((solo.wins / total) * 100);
        }
        if (!player || !player.wins || !player.losses) return 0;
        const total = player.wins + player.losses;
        if (total === 0) return 0;
        return Math.round((player.wins / total) * 100);
    }, [player]);

    const totalGames = useMemo(() => {
        if (player?.rankedData?.soloQueue) {
            return (player.rankedData.soloQueue.wins || 0) + (player.rankedData.soloQueue.losses || 0);
        }
        return (player?.wins || 0) + (player?.losses || 0);
    }, [player]);

    const currentStreak = useMemo(() => {
        if (!recentMatches || recentMatches.length === 0) return 0;
        let streak = 0;
        const lastResult = recentMatches[0].isVictory;
        for (const match of recentMatches) {
            if (match.isVictory === lastResult) streak++;
            else break;
        }
        return streak;
    }, [recentMatches]);

    const streakType = useMemo(() => {
        if (!recentMatches || recentMatches.length === 0) return 'sem dados';
        const streak = currentStreak;
        if (streak === 0) return 'sem sequência';
        const isWin = recentMatches[0].isVictory;

        const type = isWin ? 'vitória' : 'derrota';
        const suffix = streak > 1 ? 's' : '';
        const followed = streak > 1 ? 'seguidas' : 'seguida';

        return `${type}${suffix} ${followed}`;
    }, [recentMatches, currentStreak]);

    const highestMMR = useMemo(() => {
        return player?.currentMMR ? player.currentMMR + 50 : 1200; // Mock logic from Angular
    }, [player]);

    const todayWins = useMemo(() => {
        if (!recentMatches) return 0;
        const today = new Date();
        today.setHours(0, 0, 0, 0);
        const todayTs = today.getTime();

        return recentMatches.filter(m =>
            m.timestamp && m.timestamp >= todayTs && m.isVictory
        ).length;
    }, [recentMatches]);

    const getRankColor = (tier?: string) => {
        if (!tier) return '#8a8a8a';
        const t = tier.toLowerCase();
        const colors: Record<string, string> = {
            'iron': '#4a4a4a',
            'bronze': '#cd7f32',
            'silver': '#c0c0c0',
            'gold': '#ffd700',
            'platinum': '#00ff9f',
            'diamond': '#b9f2ff',
            'master': '#9933ff',
            'grandmaster': '#ff3333',
            'challenger': '#f0e68c'
        };
        return colors[t] || '#8a8a8a';
    };

    return {
        winRate,
        totalGames,
        currentStreak,
        streakType,
        highestMMR,
        todayWins,
        currentTip,
        getRankColor
    };
}
