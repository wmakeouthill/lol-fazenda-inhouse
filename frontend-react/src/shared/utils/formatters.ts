// Utility formatters - Equivalent to Angular Pipes
// Migrated from Angular frontend/src/app components

/**
 * Formata um valor monetário em BRL
 */
export function formatCurrency(value: number, currency = 'BRL'): string {
    return new Intl.NumberFormat('pt-BR', {
        style: 'currency',
        currency
    }).format(value);
}

/**
 * Formata uma data para o padrão brasileiro
 */
export function formatDate(date: Date | string): string {
    if (!date) return '-';
    return new Intl.DateTimeFormat('pt-BR').format(new Date(date));
}

/**
 * Formata uma data com hora
 */
export function formatDateTime(date: Date | string): string {
    if (!date) return '-';
    return new Intl.DateTimeFormat('pt-BR', {
        dateStyle: 'short',
        timeStyle: 'short',
    }).format(new Date(date));
}

/**
 * Formata duração em segundos para mm:ss
 */
export function formatDuration(seconds: number): string {
    if (typeof seconds !== 'number' || isNaN(seconds)) return '0:00';
    const minutes = Math.floor(seconds / 60);
    const secs = Math.floor(seconds % 60);
    return `${minutes}:${secs.toString().padStart(2, '0')}`;
}

/**
 * Formata duração de partida (minutos) para formato legível
 */
export function formatMatchDuration(seconds: number): string {
    if (!seconds) return '0m';
    const minutes = Math.floor(seconds / 60);
    return `${minutes}m`;
}

/**
 * Formata tempo de espera em segundos para formato legível
 */
export function formatWaitTime(seconds: number): string {
    if (seconds < 60) return `${seconds}s`;
    if (seconds < 3600) return `${Math.floor(seconds / 60)}m`;
    return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
}

/**
 * Formata timestamp para tempo relativo (ex: "há 5 minutos")
 */
export function formatRelativeTime(timestamp: number | Date): string {
    const date = timestamp instanceof Date ? timestamp : new Date(timestamp);
    const diff = Date.now() - date.getTime();
    const seconds = Math.floor(diff / 1000);

    if (seconds < 60) return 'Agora';
    if (seconds < 3600) return `${Math.floor(seconds / 60)}m atrás`;
    if (seconds < 86400) return `${Math.floor(seconds / 3600)}h atrás`;
    if (seconds < 604800) return `${Math.floor(seconds / 86400)}d atrás`;
    return formatDate(date);
}

/**
 * Formata KDA (Kills/Deaths/Assists)
 */
export function formatKDA(kills: number, deaths: number, assists: number): string {
    return `${kills}/${deaths}/${assists}`;
}

/**
 * Calcula e formata KDA ratio
 */
export function formatKDARatio(kills: number, deaths: number, assists: number): string {
    if (deaths === 0) return 'Perfect';
    const ratio = ((kills + assists) / deaths).toFixed(2);
    return ratio;
}

/**
 * Formata porcentagem de winrate
 */
export function formatWinRate(wins: number, losses: number): string {
    const total = wins + losses;
    if (total === 0) return '0%';
    const rate = ((wins / total) * 100).toFixed(1);
    return `${rate}%`;
}

/**
 * Formata MMR para exibição
 */
export function formatMMR(mmr: number): string {
    return `${mmr} MMR`;
}

/**
 * Formata LP para exibição
 */
export function formatLP(lp: number): string {
    if (lp > 0) return `+${lp} LP`;
    return `${lp} LP`;
}

/**
 * Formata mudança de MMR com sinal
 */
export function formatMMRChange(change: number): string {
    if (change > 0) return `+${change}`;
    return `${change}`;
}

/**
 * Formata nome do modo de jogo
 */
export function formatGameMode(gameMode: string): string {
    const modes: Record<string, string> = {
        'CLASSIC': 'Clássico',
        'ARAM': 'ARAM',
        'TUTORIAL': 'Tutorial',
        'URF': 'URF',
        'ONE_FOR_ALL': 'Um por Todos',
        'RANKED_SOLO_5x5': 'Solo/Duo',
        'RANKED_FLEX_SR': 'Flex',
        'NORMAL': 'Normal',
        'CUSTOM': 'Personalizada',
    };
    return modes[gameMode?.toUpperCase()] || gameMode || 'Desconhecido';
}

/**
 * Formata nome da lane para exibição
 */
export function formatLaneName(laneId: string): string {
    const lanes: Record<string, string> = {
        'top': 'Top',
        'jungle': 'Jungle',
        'mid': 'Mid',
        'adc': 'ADC',
        'support': 'Suporte',
        'fill': 'Fill',
    };
    return lanes[laneId?.toLowerCase()] || laneId || 'Desconhecido';
}

/**
 * Retorna ícone/emoji para a lane
 */
export function getLaneIcon(laneId: string): string {
    const icons: Record<string, string> = {
        'top': '🗡️',
        'jungle': '🌲',
        'mid': '⚡',
        'adc': '🏹',
        'support': '🛡️',
        'fill': '🎲',
    };
    return icons[laneId?.toLowerCase()] || '❓';
}

/**
 * Formata tier de rank
 */
export function formatRankTier(tier: string, rank: string): string {
    if (!tier) return 'Unranked';
    return `${tier} ${rank}`.trim();
}

/**
 * Retorna cor CSS para o tier de rank
 */
export function getRankColor(tier: string): string {
    const colors: Record<string, string> = {
        'IRON': 'var(--iron)',
        'BRONZE': 'var(--bronze)',
        'SILVER': 'var(--silver)',
        'GOLD': 'var(--gold)',
        'PLATINUM': 'var(--platinum)',
        'EMERALD': '#50C878',
        'DIAMOND': 'var(--diamond)',
        'MASTER': 'var(--master)',
        'GRANDMASTER': 'var(--grandmaster)',
        'CHALLENGER': 'var(--challenger)',
    };
    return colors[tier?.toUpperCase()] || 'var(--text-secondary)';
}

/**
 * Formata número grande para formato abreviado (1K, 1M, etc)
 */
export function formatCompactNumber(num: number): string {
    if (num >= 1000000) {
        return `${(num / 1000000).toFixed(1)}M`;
    }
    if (num >= 1000) {
        return `${(num / 1000).toFixed(1)}K`;
    }
    return num.toString();
}

/**
 * Formata nome de campeão removendo caracteres especiais
 */
export function formatChampionName(name: string): string {
    if (!name) return '';
    // Remove espaços e caracteres especiais para URLs
    return name.replace(/[^a-zA-Z0-9]/g, '');
}

/**
 * Gera URL para imagem de campeão (Data Dragon)
 */
export function getChampionImageUrl(championName: string, version = 'latest'): string {
    const formattedName = formatChampionName(championName);
    return `https://ddragon.leagueoflegends.com/cdn/${version}/img/champion/${formattedName}.png`;
}

/**
 * Gera URL para ícone de perfil (Data Dragon)
 */
export function getProfileIconUrl(iconId: number | string, version = 'latest'): string {
    return `https://ddragon.leagueoflegends.com/cdn/${version}/img/profileicon/${iconId}.png`;
}

/**
 * Gera URL para ícone de item (Data Dragon)
 */
export function getItemImageUrl(itemId: number, version = 'latest'): string {
    if (!itemId || itemId === 0) return '';
    return `https://ddragon.leagueoflegends.com/cdn/${version}/img/item/${itemId}.png`;
}

/**
 * Gera URL para ícone de spell (Data Dragon)
 */
export function getSummonerSpellUrl(spellId: number, version = 'latest'): string {
    const spellNames: Record<number, string> = {
        1: 'SummonerBoost', // Cleanse
        3: 'SummonerExhaust',
        4: 'SummonerFlash',
        6: 'SummonerHaste', // Ghost
        7: 'SummonerHeal',
        11: 'SummonerSmite',
        12: 'SummonerTeleport',
        13: 'SummonerMana', // Clarity
        14: 'SummonerDot', // Ignite
        21: 'SummonerBarrier',
        32: 'SummonerSnowball', // Mark (ARAM)
    };
    const spellName = spellNames[spellId] || 'SummonerFlash';
    return `https://ddragon.leagueoflegends.com/cdn/${version}/img/spell/${spellName}.png`;
}
