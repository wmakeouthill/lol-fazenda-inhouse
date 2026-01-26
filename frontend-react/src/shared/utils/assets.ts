// Asset URL Helpers

export function getChampionIconUrl(championIdOrName: string | number): string {
    if (!championIdOrName) return '';
    // Se for número, precisaria de um mapa (vamos assumir nome por enquanto ou mock)
    // O DDragon usa nomes (ex: Aatrox.png). 
    // TODO: Map IDs to Names if necessary using ddragon cdn version
    return `https://ddragon.leagueoflegends.com/cdn/13.24.1/img/champion/${championIdOrName}.png`;
}

export function getItemIconUrl(itemId: number): string {
    if (!itemId) return '';
    return `https://ddragon.leagueoflegends.com/cdn/13.24.1/img/item/${itemId}.png`;
}

export function getSummonerSpellUrl(spellId: number): string {
    // Placeholder - mapping IDs to names is tricky without static data
    return `https://ddragon.leagueoflegends.com/cdn/13.24.1/img/spell/${spellId}.png`;
}
