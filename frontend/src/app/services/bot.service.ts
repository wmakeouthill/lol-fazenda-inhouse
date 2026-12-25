import { fullName, sameName, nameKey } from '../utils/names';
import { Injectable } from '@angular/core';

/** Reconhece bots e compara jogadores pela regra única de nomes. */
@Injectable({
    providedIn: 'root'
})
export class BotService {

    /**
     * Verifica se um jogador é um bot
     */
    isBot(player: any): boolean {
        if (!player) {
            return false;
        }

        // Verificar se é um bot baseado no nome
        const playerName = player.name || player.summonerName || player.displayName || player.gameName || '';

        // ✅ SIMPLIFICADO: Apenas padrão Bot1, Bot2, Bot3, etc.
        const botPattern = /^Bot\d+$/i;
        return botPattern.test(playerName);
    }

    /**
     * Método auxiliar para comparar jogadores de forma consistente
     */
    comparePlayers(player1: any, player2: any): boolean {
        if (!player1 || !player2) return false;

        const id1 = player1.id?.toString();
        if (id1 && id1 === player2.id?.toString()) {
            return true;
        }

        return sameName(fullName(player1), fullName(player2));
    }

    /**
     * Compara um jogador com um ID específico usando identificadores padronizados
     */
    comparePlayerWithId(player: any, targetId: string): boolean {
        if (!player || !targetId) {
            return false;
        }
        return this.normalizePlayerIdentifier(player) === nameKey(targetId);
    }

    /**
     * ✅ NOVO: Padronizar identificador do jogador (igual ao backend)
     */
    private normalizePlayerIdentifier(playerInfo: any): string {
        if (!playerInfo) return '';

        // Prioridade 1: gameName#tagLine (padrão)
        if (playerInfo.gameName && playerInfo.tagLine) {
            return nameKey(`${playerInfo.gameName}#${playerInfo.tagLine}`);
        }

        // Prioridade 2: displayName (se já está no formato correto)
        if (playerInfo.displayName && playerInfo.displayName.includes('#')) {
            return nameKey(playerInfo.displayName);
        }

        // Prioridade 3: summonerName (fallback)
        if (playerInfo.summonerName) {
            return nameKey(playerInfo.summonerName);
        }

        // Prioridade 4: name (fallback)
        if (playerInfo.name) {
            return nameKey(playerInfo.name);
        }

        return '';
    }
}
