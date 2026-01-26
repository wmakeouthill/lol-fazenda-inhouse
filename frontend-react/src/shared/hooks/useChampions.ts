import { useQuery } from '@tanstack/react-query';
import { api } from '@/shared/services/api';

export interface Champion {
    id: string; // "Aatrox"
    key: string; // "266"
    name: string;
    title: string;
    blurb: string;
    info: {
        attack: number;
        defense: number;
        magic: number;
        difficulty: number;
    };
    image: {
        full: string;
        sprite: string;
        group: string;
        x: number;
        y: number;
        w: number;
        h: number;
    };
    tags: string[];
    partype: string;
    stats: any;
}

// Fixed version for Data Dragon
const DDRAGON_VERSION = '13.24.1'; // Should retrieve from a config or API

export function useChampions() {

    // Fetch latest version first (optional, for now hardcoded or env)

    const { data: championsMap, isLoading, error } = useQuery({
        queryKey: ['champions'],
        queryFn: async () => {
            // Option 1: Fetch from our backend which proxies/caches Riot
            // Option 2: Fetch directly from DataDragon CDN (faster for frontend)
            // Angular implementation likely used local or DataDragon.
            // Using DataDragon directly for performance as it's static data.

            const response = await fetch(`https://ddragon.leagueoflegends.com/cdn/${DDRAGON_VERSION}/data/pt_BR/champion.json`);
            if (!response.ok) {
                throw new Error('Failed to fetch champions');
            }
            const data = await response.json();
            return data.data as Record<string, Champion>;
        },
        staleTime: 1000 * 60 * 60 * 24, // 24 hours
        gcTime: 1000 * 60 * 60 * 24, // Keep in cache for 24h
    });

    const getChampionByKey = (key: string | number): Champion | undefined => {
        if (!championsMap) return undefined;
        // Search by Key (string representation of number)
        const keyStr = String(key);
        return Object.values(championsMap).find(c => c.key === keyStr);
    };

    const getChampionByName = (name: string): Champion | undefined => {
        if (!championsMap) return undefined;
        // Ex: "Wukong" might be "MonkeyKing" in ID.
        // DataDragon IDs are PascalCase (e.g. "MissFortune")
        return Object.values(championsMap).find(c =>
            c.name.toLowerCase() === name.toLowerCase() ||
            c.id.toLowerCase() === name.toLowerCase()
        );
    };

    const getChampionIconUrl = (championIdOrName: string | number) => {
        const champion = typeof championIdOrName === 'number' || /^\d+$/.test(String(championIdOrName))
            ? getChampionByKey(championIdOrName)
            : getChampionByName(String(championIdOrName));

        if (champion) {
            return `https://ddragon.leagueoflegends.com/cdn/${DDRAGON_VERSION}/img/champion/${champion.image.full}`;
        }
        // Fallback/Default
        return `https://ddragon.leagueoflegends.com/cdn/${DDRAGON_VERSION}/img/profileicon/29.png`;
    };

    const getChampionSplashUrl = (championIdOrName: string | number) => {
        const champion = typeof championIdOrName === 'number' || /^\d+$/.test(String(championIdOrName))
            ? getChampionByKey(championIdOrName)
            : getChampionByName(String(championIdOrName));

        if (champion) {
            return `https://ddragon.leagueoflegends.com/cdn/img/champion/splash/${champion.id}_0.jpg`;
        }
        return '';
    };

    return {
        champions: championsMap ? Object.values(championsMap) : [],
        championsMap,
        isLoading,
        error,
        getChampionByKey,
        getChampionByName,
        getChampionIconUrl,
        getChampionSplashUrl
    };
}
